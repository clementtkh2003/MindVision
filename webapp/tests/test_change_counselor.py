"""Phase 1 intakes are shared; accepted clients are private; a client can change counselor."""
import os
import sys
import pymysql
from datetime import date, timedelta

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_change_test'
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
    results.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))


def db():
    return pymysql.connect(host='localhost', user='root', password='', database=TEST_DB,
                           cursorclass=pymysql.cursors.DictCursor, autocommit=True)


CRISIS = 'I feel hopeless and I want to end my life.'

try:
    import init_db
    init_db.init_db()
    from app import app

    def login(email, pw):
        cl = app.test_client()
        r = cl.post('/login', json={'email': email, 'password': pw})
        assert r.status_code == 200, r.get_json()
        return cl

    admin = login('admin@mindvision.com', 'admin123')
    for name, email in (('Dr. B', 'b@test.com'), ('Dr. C', 'c@test.com')):
        assert admin.post('/api/admin/counselors', json={'name': name, 'email': email, 'password': 'Password-123', 'specialization': 'CBT'}).status_code == 201
    A = login('counselor@mindvision.com', 'counselor123')
    B = login('b@test.com', 'Password-123')
    C = login('c@test.com', 'Password-123')

    def sees(cl, cid):
        queue = [x['client_id'] for x in cl.get('/api/triage_list').get_json()['clients']]
        out = {'queue': cid in queue, 'page': cl.get(f'/client/{cid}').status_code == 200,
               'journals': cl.get(f'/api/journals/{cid}').status_code == 200,
               'progress': cl.get(f'/api/progress/{cid}').status_code == 200,
               'chat': cl.get(f'/api/chat/{cid}').status_code == 200}
        return {k for k, v in out.items() if v}

    def titles(cl):
        return [n['notification_title'] for n in cl.get('/api/notifications').get_json()['notifications']]

    # ---- Point 1: Phase 1 is open to all, accepted is private
    xc = app.test_client()
    reg = xc.post('/register', json={'name': 'Client X', 'email': 'x@test.com', 'password': 'password123'}).get_json()
    cid = reg['client_id']
    xc.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    check('Phase 1 intake: every counselor sees it', all('queue' in sees(cl, cid) for cl in (A, B, C)))
    check('A accepts', A.post(f'/api/accept_client/{cid}').status_code == 200)
    check('accepted: only A sees the client', sees(B, cid) == set() and sees(C, cid) == set() and {'queue', 'page', 'journals', 'progress', 'chat'} <= sees(A, cid))

    # A works with the client
    A.post(f'/api/progress/{cid}', json={'goal': 'Sleep routine', 'notes': 'Progress note by Dr. Smith'})
    A.post(f'/api/chat/{cid}', json={'message': 'Private message from Dr. Smith'})
    xc.post(f'/api/chat/{cid}', json={'message': 'Private reply to Dr. Smith'})
    tid = [x for x in A.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid][0]['triage_id']
    A.post(f'/api/triage/{tid}/validate_phase2', json={'confirmed_type': 'Suicidal risk', 'validated_priority': 'Severe', 'vital_notes': 'HR 104, poor sleep', 'clinical_notes': 'Safety plan agreed'})
    day = (date.today() + timedelta(days=5)).isoformat()
    xc.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '10:00'})
    aid = [a for a in A.get('/api/counselor/appointments').get_json()['appointments'] if a['client_id'] == cid][0]['appoint_id']
    A.post(f'/api/counselor/appointment_response/{aid}', json={'response': 'Accept'})
    page = xc.get('/client_dashboard').get_data(as_text=True)
    check('client dashboard offers Change counselor', 'openChangeCounselor()' in page and 'id="changeCounselorModal"' in page)

    # ---- Change counselor
    check('counselor cannot use the client endpoint', A.post('/api/client/change_counselor', json={}).status_code == 403)
    r = xc.post('/api/client/change_counselor', json={'reason': 'I would like someone who specialises in anxiety.'})
    check('client changes counselor', r.status_code == 200 and r.get_json()['cancelled_sessions'] == 1, r.get_json())
    check('A loses all access', sees(A, cid) == set(), sees(A, cid))
    check('A is told the client moved on', 'Client changed counselor' in titles(A))
    with db().cursor() as c:
        c.execute("SELECT appoint_status FROM Appointment WHERE appoint_id = %s", (aid,))
        check('upcoming session with A is cancelled', c.fetchone()['appoint_status'] == 'Cancelled')
    check('A cannot take the client back from the queue', A.post(f'/api/accept_client/{cid}').status_code == 403)
    check('B and C see the client in the Phase 1 queue', 'queue' in sees(B, cid) and 'queue' in sees(C, cid))
    row = [x for x in B.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid][0]
    check('the reopened case is Phase 1, unowned, keeps the risk level',
          row['triage_counselor_id'] is None and row['triage_phase'].startswith('Phase 1') and row['client_risk_level'] == 'Severe', row)
    check('B and C are told a client is looking for a counselor',
          'Client looking for a new counselor' in titles(B) and 'Client looking for a new counselor' in titles(C))
    check('client has no counselor until one accepts',
          'Not assigned yet' in xc.get('/client_dashboard').get_data(as_text=True)
          and xc.get(f'/api/chat/{cid}').get_json()['messages'] == [])
    check('changing again without a counselor is refused (400)', xc.post('/api/client/change_counselor', json={}).status_code == 400)

    # ---- New counselor accepts
    check('B accepts', B.post(f'/api/accept_client/{cid}').status_code == 200)
    check('now only B sees the client', sees(C, cid) == set() and sees(A, cid) == set() and 'page' in sees(B, cid))
    notes = [p['cp_activity_notes'] for p in B.get(f'/api/progress/{cid}').get_json()['progress']]
    check('B sees the previous progress notes', 'Progress note by Dr. Smith' in notes, notes)
    journals = B.get(f'/api/journals/{cid}').get_json()['journals']
    check('B sees previous assessments with their levels', len(journals) >= 1 and journals[0]['risk_sentiment_result'] is not None)
    detail = B.get(f'/client/{cid}').get_data(as_text=True)
    check('B sees the earlier case notes and the reason',
          'Safety plan agreed' in detail and 'HR 104, poor sleep' in detail and 'specialises in anxiety' in detail)
    chat_b = [m['chat_content'] for m in B.get(f'/api/chat/{cid}').get_json()['messages']]
    check('B does NOT see the previous chat', not any('Dr. Smith' in m for m in chat_b), chat_b)
    chat_x = [m['chat_content'] for m in xc.get(f'/api/chat/{cid}').get_json()['messages']]
    check('client chat now shows the thread with B (empty)', chat_x == [], chat_x)
    check('client dashboard shows the new counselor', 'Dr. B' in xc.get('/client_dashboard').get_data(as_text=True))

    # ---- Later results stay with B
    a_alerts = len([t for t in titles(A) if 'Triage' in t or 'Alert' in t])
    xc.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    check('new crisis journal goes to B only', 'queue' in sees(B, cid) and sees(C, cid) == set() and sees(A, cid) == set())
    check('A gets no alert for the new result', len([t for t in titles(A) if 'Triage' in t or 'Alert' in t]) == a_alerts)
    with db().cursor() as c:
        c.execute("SELECT counselor_id, triage_status FROM TriageRecord WHERE client_id = %s ORDER BY triage_id", (cid,))
        cases = c.fetchall()
    check('case history: A transferred, B open', cases[0]['triage_status'] == 'Transferred' and cases[0]['counselor_id'] == 1
          and all(x['counselor_id'] == 2 for x in cases[1:]), cases)

    # B validates and archives; the next result returns to B, never to A
    open_tid = [x for x in B.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid][0]['triage_id']
    B.post(f'/api/chat/{cid}', json={'message': 'Hello from Dr. B'})
    xc.post(f'/api/chat/{cid}', json={'message': 'Hello Dr. B'})
    B.post(f'/api/triage/{open_tid}/validate_phase2', json={'confirmed_type': 'Depression', 'validated_priority': 'Moderate', 'vital_notes': 'ok', 'clinical_notes': 'ok'})
    check('B archives', B.post(f'/api/triage/archive/{open_tid}').status_code == 200)
    xc.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    check('after B archives, a new result returns to B (not A, not shared)',
          'queue' in sees(B, cid) and sees(A, cid) == set() and sees(C, cid) == set())

    # ---- Client who changes before anyone else is available still goes to the shared queue
    yc = app.test_client()
    yid = yc.post('/register', json={'name': 'Client Y', 'email': 'y@test.com', 'password': 'password123'}).get_json()['client_id']
    yc.post(f'/api/assessments/{yid}', json={'journal': CRISIS})
    C.post(f'/api/accept_client/{yid}')
    yc.post('/api/client/change_counselor', json={})
    yc.post(f'/api/assessments/{yid}', json={'journal': CRISIS})
    row = [x for x in A.get('/api/triage_list').get_json()['clients'] if x['client_id'] == yid]
    check('new result after a change (nobody accepted yet) stays in the shared queue, not with C',
          row and row[0]['triage_counselor_id'] is None and 'queue' not in sees(C, yid), row)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
