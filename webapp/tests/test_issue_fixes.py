"""Checks S3, S4, S5, S7, S9 against a throwaway database."""
import os
import sys
import pymysql
from datetime import date, timedelta


def _day(n):
    """A date n days from today, so session dates never fall in the past."""
    return (date.today() + timedelta(days=n)).isoformat()

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_issue_test'
os.environ['DB_NAME'] = TEST_DB
WEBAPP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WEBAPP)
os.chdir(WEBAPP)

root = pymysql.connect(host='localhost', user='root', password='')
with root.cursor() as c:
    c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    c.execute(f'CREATE DATABASE {TEST_DB}')
root.close()

results = []


def check(name, cond, detail=''):
    results.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))


def db():
    return pymysql.connect(host='localhost', user='root', password='', database=TEST_DB,
                           cursorclass=pymysql.cursors.DictCursor, autocommit=True)


try:
    import init_db
    init_db.init_db()
    from app import app, socketio
    from werkzeug.security import generate_password_hash

    def login(email, pw, ip='127.0.0.1'):
        cl = app.test_client()
        cl.environ_base['REMOTE_ADDR'] = ip
        resp = cl.post('/login', json={'email': email, 'password': pw})
        assert resp.status_code == 200, (email, resp.status_code, resp.get_json())
        return cl

    admin = login('admin@mindvision.com', 'admin123')
    couns1 = login('counselor@mindvision.com', 'counselor123')
    client1 = login('client@mindvision.com', 'client123')

    # second counselor
    with db().cursor() as c:
        c.execute("INSERT INTO User (user_full_name, user_email, user_password, user_role) VALUES ('Dr. Second', 'second@test.com', %s, 'Counselor')",
                  (generate_password_hash('second123', method='pbkdf2:sha256'),))
        c.execute("INSERT INTO Counselor (user_id, counselor_specialization) VALUES (%s, 'CBT')", (c.lastrowid,))
        couns2_id = c.lastrowid
        c.execute("SELECT client_id FROM Client c JOIN User u ON u.user_id = c.user_id WHERE u.user_email = 'client@mindvision.com'")
        seed_cid = c.fetchone()['client_id']
    couns2 = login('second@test.com', 'second123')

    # ---------------- S3: delete an assessment that has a triage record
    newc = app.test_client()
    new_cid = newc.post('/register', json={'name': 'S3 Client', 'email': 's3@test.com', 'password': 'password123'}).get_json()['client_id']
    resp = newc.post(f'/api/assessments/{new_cid}', json={'journal': 'I feel hopeless and I want to end my life. Nothing helps anymore.'})
    check('S3 setup: risky journal submitted', resp.status_code == 200, resp.get_json())
    with db().cursor() as c:
        c.execute("""SELECT ca.ca_id, tr.triage_id FROM ClinicalAssessment ca JOIN AIRiskProfile ap ON ap.ca_id = ca.ca_id
                     JOIN TriageRecord tr ON tr.risk_profile_id = ap.risk_profile_id WHERE ca.client_id = %s""", (new_cid,))
        row = c.fetchone()
    check('S3 setup: triage record points at the AI result', row is not None)
    resp = admin.post(f'/api/assessments/{row["ca_id"]}/delete')
    check('S3 delete assessment with triage link succeeds (was 500)', resp.status_code == 200, (resp.status_code, resp.get_json()))
    with db().cursor() as c:
        c.execute("SELECT COUNT(*) n FROM ClinicalAssessment WHERE ca_id = %s", (row['ca_id'],))
        gone = c.fetchone()['n'] == 0
        c.execute("SELECT risk_profile_id FROM TriageRecord WHERE triage_id = %s", (row['triage_id'],))
        tr = c.fetchone()
    check('S3 assessment removed', gone)
    check('S3 triage record kept, link cleared', tr is not None and tr['risk_profile_id'] is None, tr)

    # ---------------- S4: admin progress note
    resp = admin.post(f'/api/progress/{new_cid}', json={'goal': 'Sleep', 'notes': 'Admin note'})
    check('S4 admin note for client without counselor -> 400 (was 500)', resp.status_code == 400, (resp.status_code, resp.get_json()))
    resp = admin.post(f'/api/progress/{seed_cid}', json={'goal': 'Sleep', 'notes': 'Admin note for seeded client'})
    check('S4 admin note for assigned client -> 200', resp.status_code == 200, (resp.status_code, resp.get_json()))
    with db().cursor() as c:
        c.execute("SELECT counselor_id, cp_activity_notes FROM ClinicalProgress WHERE client_id = %s ORDER BY cp_id DESC LIMIT 1", (seed_cid,))
        cp = c.fetchone()
    check('S4 note linked to assigned counselor and encrypted', cp['counselor_id'] == 1 and cp['cp_activity_notes'].startswith('ENC::GCM::v1::'), cp)

    # ---------------- S5: chat threads per counselor
    before = couns1.get(f'/api/chat/{seed_cid}').get_json()['messages']
    check('S5 setup: counselor 1 has seeded messages', len(before) > 0)
    with db().cursor() as c:
        c.execute("INSERT INTO TriageRecord (client_id, counselor_id, triage_status) VALUES (%s, %s, 'Accepted')", (seed_cid, couns2_id))
    msgs2 = couns2.get(f'/api/chat/{seed_cid}').get_json()['messages']
    check('S5 new counselor does not see previous counselor\'s messages', msgs2 == [], len(msgs2))
    check('S5 new counselor posts in own thread', couns2.post(f'/api/chat/{seed_cid}', json={'message': 'Hello from counselor two'}).status_code == 200)
    msgs1 = couns1.get(f'/api/chat/{seed_cid}').get_json()['messages']
    check('S5 counselor 1 does not see counselor 2 message', all(m['chat_content'] != 'Hello from counselor two' for m in msgs1) and len(msgs1) == len(before))
    check('S5 counselor 2 sees own message', [m['chat_content'] for m in couns2.get(f'/api/chat/{seed_cid}').get_json()['messages']] == ['Hello from counselor two'])
    check('S5 the removed mobile endpoint is gone (404)', couns2.get(f'/api/mobile/chat/{seed_cid}').status_code == 404)
    # Current rule: consultations are private to client and counselor; admins are refused
    check('S5 admin cannot read consultation chat (403)', admin.get(f'/api/chat/{seed_cid}').status_code == 403)
    # Current rule (resolve_assigned_counselor): the seed session is in the past, so the client's
    # counselor is the owner of the newest open case, counselor 2; the client sees only that thread.
    cm = client1.get(f'/api/chat/{seed_cid}').get_json()['messages']
    check('S5 client sees thread with current counselor only', len(cm) == 1 and all(m['counselor_id'] == couns2_id for m in cm), [m['counselor_id'] for m in cm])

    # live socket: rooms are per (client, counselor)
    sc_client = socketio.test_client(app, flask_test_client=client1)
    sc_c1 = socketio.test_client(app, flask_test_client=couns1)
    sc_c2 = socketio.test_client(app, flask_test_client=couns2)
    for s in (sc_client, sc_c1, sc_c2):
        s.emit('join_chat', {'client_id': seed_cid})
        s.get_received()
    sc_c2.emit('send_chat_message', {'client_id': seed_cid, 'message': 'socket from counselor two'})
    got_client = [e for e in sc_client.get_received() if e['name'] == 'new_message']
    got_c1 = [e for e in sc_c1.get_received() if e['name'] == 'new_message']
    got_c2 = [e for e in sc_c2.get_received() if e['name'] == 'new_message']
    check('S5 socket: counselor 2 message reaches the client but not counselor 1', len(got_client) == 1 and not got_c1, (got_client, got_c1))
    check('S5 socket: counselor 2 receives own message', len(got_c2) == 1)
    sc_client.emit('send_chat_message', {'client_id': seed_cid, 'message': 'socket from client'})
    got_c1 = [e for e in sc_c1.get_received() if e['name'] == 'new_message']
    got_c2 = [e for e in sc_c2.get_received() if e['name'] == 'new_message']
    check('S5 socket: client message reaches current counselor (2) only', len(got_c2) == 1 and not got_c1, (got_c1, got_c2))
    for s in (sc_client, sc_c1, sc_c2):
        s.disconnect()

    # ---------------- S7: appointment length validation
    base = {'client_id': seed_cid, 'date': _day(39), 'time': '10:00'}
    for bad, label in (('abc', 'text'), (5, 'too short'), (600, 'too long'), (True, 'boolean'), (-50, 'negative')):
        resp = couns1.post('/api/counselor/arrange_appointment', json={**base, 'duration_minutes': bad})
        check(f'S7 arrange rejects {label} duration -> 400', resp.status_code == 400, (resp.status_code, resp.get_json()))
    resp = couns1.post('/api/counselor/arrange_appointment', json={**base, 'time': '23:30', 'duration_minutes': 50})
    check('S7 arrange rejects session past midnight -> 400', resp.status_code == 400, (resp.status_code, resp.get_json()))
    resp = couns1.post('/api/counselor/arrange_appointment', json={**base, 'duration_minutes': '60'})
    check('S7 arrange accepts 60 minutes', resp.status_code == 200, resp.get_json())
    with db().cursor() as c:
        c.execute("SELECT appoint_start_time, appoint_end_time FROM Appointment WHERE client_id = %s AND appoint_date = %s", (seed_cid, _day(39)))
        ap = c.fetchone()
    check('S7 end time = start + 60 min', str(ap['appoint_end_time']) == '11:00:00', ap)
    resp = couns1.post('/api/counselor/arrange_appointment', json={**base, 'date': _day(40)})
    check('S7 default 50 minutes still works', resp.status_code == 200, resp.get_json())
    resp = client1.post('/api/matching/request', json={'counselor_id': 1, 'date': _day(41), 'time': '10:00', 'duration_minutes': 'x'})
    check('S7 client request rejects bad duration -> 400', resp.status_code == 400, resp.status_code)
    with db().cursor() as c:
        c.execute("SELECT appoint_id FROM Appointment WHERE client_id = %s AND appoint_date = %s", (seed_cid, _day(39)))
        aid = c.fetchone()['appoint_id']
    resp = couns1.post(f'/api/appointment/{aid}/reschedule', json={'date': _day(42), 'time': '10:00', 'duration_minutes': 0})
    check('S7 reschedule rejects bad duration -> 400', resp.status_code == 400, resp.status_code)

    # ---------------- S9: logout method and login rate limit
    check('S9 GET /logout no longer logs out (405)', client1.get('/logout').status_code == 405)
    check('S9 session still valid after GET /logout', client1.get('/client_dashboard').status_code == 200)
    resp = client1.post('/logout')
    check('S9 POST /logout redirects', resp.status_code == 302)
    check('S9 session cleared after POST /logout', client1.get('/client_dashboard').status_code != 200)
    html = client1.get('/login').get_data(as_text=True)
    page = login('client@mindvision.com', 'client123', ip='10.0.0.1').get('/client_dashboard').get_data(as_text=True)
    check('S9 sidebar uses a POST form for logout', '<form method="post" action="/logout"' in page and 'href="/logout"' not in page)

    t = app.test_client()
    t.environ_base['REMOTE_ADDR'] = '10.0.0.2'
    codes = [t.post('/login', json={'email': 'counselor@mindvision.com', 'password': 'wrong'}).status_code for _ in range(5)]
    check('S9 first 5 wrong passwords -> 401', codes == [401] * 5, codes)
    resp = t.post('/login', json={'email': 'counselor@mindvision.com', 'password': 'counselor123'})
    check('S9 6th attempt blocked even with right password -> 429', resp.status_code == 429 and 'Retry-After' in resp.headers, resp.status_code)
    print('   message:', resp.get_json()['message'])
    other = app.test_client()
    other.environ_base['REMOTE_ADDR'] = '10.0.0.3'
    check('S9 lock is per account: blocked account blocked from other IP too',
          other.post('/login', json={'email': 'counselor@mindvision.com', 'password': 'counselor123'}).status_code == 429)
    check('S9 other accounts unaffected', other.post('/login', json={'email': 'admin@mindvision.com', 'password': 'admin123'}).status_code == 200)

    ipc = app.test_client()
    ipc.environ_base['REMOTE_ADDR'] = '10.0.0.4'
    codes = [ipc.post('/login', json={'email': f'nobody{i}@test.com', 'password': 'x'}).status_code for i in range(20)]
    check('S9 20 failures from one IP -> 401 each', codes == [401] * 20)
    check('S9 21st attempt from that IP blocked -> 429',
          ipc.post('/login', json={'email': 'client@mindvision.com', 'password': 'client123'}).status_code == 429)

    from modules import auth_module
    auth_module._login_failures.clear()
    good = app.test_client()
    good.environ_base['REMOTE_ADDR'] = '10.0.0.5'
    for _ in range(3):
        good.post('/login', json={'email': 'client@mindvision.com', 'password': 'bad'})
    good.post('/login', json={'email': 'client@mindvision.com', 'password': 'client123'})
    check('S9 success clears the account counter', 'acct:client@mindvision.com' not in auth_module._login_failures)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('\nScratch database dropped.')

failed = [n for n, ok in results if not ok]
print(f'{len(results) - len(failed)}/{len(results)} checks passed')
sys.exit(1 if failed else 0)
