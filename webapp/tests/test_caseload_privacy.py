"""A client validated by counselor A must not appear for counselor B, now or after new results."""
import os
import sys
import pymysql
from datetime import date, timedelta


def _day(n):
    """A date n days from today, so session dates never fall in the past."""
    return (date.today() + timedelta(days=n)).isoformat()

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_privacy_test'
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


CRISIS = 'I feel hopeless and I want to end my life. Nothing helps anymore.'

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
    r = admin.post('/api/admin/counselors', json={'name': 'Dr. B', 'email': 'b@test.com', 'password': 'Password-B1', 'specialization': 'CBT'})
    assert r.status_code == 201
    A = login('counselor@mindvision.com', 'counselor123')
    B = login('b@test.com', 'Password-B1')

    def b_sees(cid):
        """Everything counselor B can reach for this client."""
        queue = [x['client_id'] for x in B.get('/api/triage_list').get_json()['clients']]
        out = {
            'queue': cid in queue,
            'page': B.get(f'/client/{cid}').status_code == 200,
            'journals': B.get(f'/api/journals/{cid}').status_code == 200,
            'progress': B.get(f'/api/progress/{cid}').status_code == 200,
            'chat': B.get(f'/api/chat/{cid}').status_code == 200,
        }
        return {k: v for k, v in out.items() if v}

    def consult(counselor_cl, client_cl, cid):
        # Phase 2 needs a consultation first: a chat in which both have written
        counselor_cl.post(f'/api/chat/{cid}', json={'message': 'Hello, I have read your journal. How are you today?'})
        client_cl.post(f'/api/chat/{cid}', json={'message': 'Not great, thank you for reaching out.'})

    def b_alerts():
        return [n for n in B.get('/api/notifications').get_json()['notifications'] if n['notification_type'] == 'Triage']

    # 1. New client, risky journal -> shared intake queue (both counselors may see it before acceptance)
    cl = app.test_client()
    cid = cl.post('/register', json={'name': 'Client X', 'email': 'x@test.com', 'password': 'password123'}).get_json()['client_id']
    cl.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    check('unassigned intake is in B\'s queue before anyone accepts (shared queue)', b_sees(cid).get('queue'))

    # 2. A accepts and validates
    check('A accepts', A.post(f'/api/accept_client/{cid}').status_code == 200)
    tid = [x for x in A.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid][0]['triage_id']
    consult(A, cl, cid)
    r = A.post(f'/api/triage/{tid}/validate_phase2', json={'confirmed_type': 'Suicidal risk', 'validated_priority': 'Severe', 'vital_notes': 'HR 100', 'clinical_notes': 'Safety plan'})
    check('A validates Phase 2', r.status_code == 200, r.get_json())
    check('after validation B sees nothing', b_sees(cid) == {}, b_sees(cid))
    alerts_before = len(b_alerts())

    # 3. The validated client submits new results
    cl.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    check('new crisis journal: B still sees nothing', b_sees(cid) == {}, b_sees(cid))
    cl.post(f'/api/assessments/phq9/{cid}', json={'answers': [3, 3, 3, 3, 3, 3, 3, 3, 2]})
    cl.post(f'/api/assessments/gad7/{cid}', json={'answers': [3, 3, 3, 3, 3, 3, 3]})
    check('new PHQ-9 / GAD-7: B still sees nothing', b_sees(cid) == {}, b_sees(cid))
    check('B received no triage alerts for the validated client', len(b_alerts()) == alerts_before, b_alerts())
    with db().cursor() as c:
        c.execute("SELECT triage_id, counselor_id, triage_status FROM TriageRecord WHERE client_id = %s ORDER BY triage_id", (cid,))
        cases = c.fetchall()
    check('every case for the client belongs to A', all(x['counselor_id'] == 1 for x in cases), cases)

    # 4. B tries to act on the client
    check('B cannot accept the client', B.post(f'/api/accept_client/{cid}').status_code in (403, 404, 409))
    open_tid = cases[-1]['triage_id']
    check('B cannot write triage notes', B.post(f'/api/triage/{open_tid}/notes', json={'notes': 'x'}).status_code == 403)
    check('B cannot validate Phase 2', B.post(f'/api/triage/{open_tid}/validate_phase2', json={'confirmed_type': 'Normal', 'validated_priority': 'Mild', 'vital_notes': 'x', 'clinical_notes': 'x'}).status_code == 403)
    check('B cannot archive', B.post(f'/api/triage/archive/{open_tid}').status_code == 403)
    check('B cannot reclassify', B.post(f'/api/triage/reclassify/{cid}', json={'risk_level': 'Mild', 'notes': 'x'}).status_code == 403)
    check('B cannot add progress notes', B.post(f'/api/progress/{cid}', json={'goal': 'x', 'notes': 'x'}).status_code == 403)
    check('B cannot message the client', B.post(f'/api/chat/{cid}', json={'message': 'hi'}).status_code == 403)
    check('B cannot recalculate the AI profile', B.post(f'/api/ai/recalculate_profile/{cid}').status_code == 403)
    with db().cursor() as c:
        c.execute("SELECT user_id FROM Client WHERE client_id = %s", (cid,))
        x_user = c.fetchone()['user_id']
    check('B cannot send the client notifications', B.post('/api/notifications/send', json={'user_id': x_user, 'message': 'hi'}).status_code == 403)
    check('B cannot invite the client to a session', B.post('/api/counselor/arrange_appointment', json={'client_id': cid, 'date': _day(49), 'time': '10:00'}).status_code == 403)

    # 5. A validates, then archives; the client writes again -> back to A, not the shared queue
    def a_alerts():
        return [n for n in A.get('/api/notifications').get_json()['notifications'] if n['notification_type'] == 'Triage']

    cl2 = app.test_client()
    cid2 = cl2.post('/register', json={'name': 'Client Y', 'email': 'y@test.com', 'password': 'password123'}).get_json()['client_id']
    cl2.post(f'/api/assessments/{cid2}', json={'journal': CRISIS})
    A.post(f'/api/accept_client/{cid2}')
    t2 = [x for x in A.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid2][0]['triage_id']
    consult(A, cl2, cid2)
    A.post(f'/api/triage/{t2}/validate_phase2', json={'confirmed_type': 'Depression', 'validated_priority': 'Moderate', 'vital_notes': 'ok', 'clinical_notes': 'ok'})
    check('A archives the validated case', A.post(f'/api/triage/archive/{t2}').status_code == 200)
    b_before, a_before = len(b_alerts()), len(a_alerts())
    cl2.post(f'/api/assessments/{cid2}', json={'journal': CRISIS})
    check('archived client writes again: B sees nothing', b_sees(cid2) == {}, b_sees(cid2))
    check('archived client writes again: B gets no alert', len(b_alerts()) == b_before)
    check('the new case goes to A\'s queue', cid2 in [x['client_id'] for x in A.get('/api/triage_list').get_json()['clients']])
    check('A is alerted', len(a_alerts()) == a_before + 1)
    check('A can open the returning client again', A.get(f'/client/{cid2}').status_code == 200 and A.get(f'/api/journals/{cid2}').status_code == 200)

    # 6. Previous counselor suspended -> shared queue, so the client is not left without help
    cl4 = app.test_client()
    cid4 = cl4.post('/register', json={'name': 'Client W', 'email': 'w@test.com', 'password': 'password123'}).get_json()['client_id']
    cl4.post(f'/api/assessments/{cid4}', json={'journal': CRISIS})
    B.post(f'/api/accept_client/{cid4}')
    t4 = [x for x in B.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid4][0]['triage_id']
    consult(B, cl4, cid4)
    B.post(f'/api/triage/{t4}/validate_phase2', json={'confirmed_type': 'Depression', 'validated_priority': 'Moderate', 'vital_notes': 'ok', 'clinical_notes': 'ok'})
    B.post(f'/api/triage/archive/{t4}')
    with db().cursor() as c:
        c.execute("SELECT user_id FROM User WHERE user_email = 'b@test.com'")
        b_user = c.fetchone()['user_id']
    check('admin suspends B', admin.post(f'/api/admin/user/{b_user}/status', json={'status': 'Suspended'}).status_code == 200)
    cl4.post(f'/api/assessments/{cid4}', json={'journal': CRISIS})
    w_row = [x for x in A.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid4]
    check('client of a suspended counselor goes to the shared queue', w_row and w_row[0]['triage_counselor_id'] is None, w_row)
    check('re-activate B', admin.post(f'/api/admin/user/{b_user}/status', json={'status': 'Active'}).status_code == 200)
    B = login('b@test.com', 'Password-B1')  # suspension revoked B's old session

    # 7. A leftover unowned open case for a client A handled before is claimed by A on the next result
    cl5 = app.test_client()
    cid5 = cl5.post('/register', json={'name': 'Client V', 'email': 'v@test.com', 'password': 'password123'}).get_json()['client_id']
    with db().cursor() as c:
        c.execute("INSERT INTO TriageRecord (client_id, counselor_id, triage_status) VALUES (%s, 1, 'Archived')", (cid5,))
        c.execute("INSERT INTO TriageRecord (client_id, counselor_id, triage_status, triage_priority) VALUES (%s, NULL, 'Pending Validation', 'Moderate')", (cid5,))
    check('before: leftover unowned case is visible to B', b_sees(cid5).get('queue'))
    cl5.post(f'/api/assessments/{cid5}', json={'journal': CRISIS})
    check('after the next result: A owns it and B sees nothing', b_sees(cid5) == {}, b_sees(cid5))

    print('\n--- edge case (reported) ---')

    # 5b. Admin validates an intake nobody accepted, client writes again
    cl3 = app.test_client()
    cid3 = cl3.post('/register', json={'name': 'Client Z', 'email': 'z@test.com', 'password': 'password123'}).get_json()['client_id']
    cl3.post(f'/api/assessments/{cid3}', json={'journal': CRISIS})
    t3 = [x for x in admin.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid3][0]['triage_id']
    r = admin.post(f'/api/triage/{t3}/validate_phase2', json={'confirmed_type': 'Suicidal risk', 'validated_priority': 'Severe', 'vital_notes': 'ok', 'clinical_notes': 'ok'})
    check('admin cannot validate an intake nobody accepted (no counselor has consulted the client)', r.status_code == 409, r.get_json())
    print('  -> B sees right after:', b_sees(cid3))
    cl3.post(f'/api/assessments/{cid3}', json={'journal': CRISIS})
    print('  -> after a new crisis journal B sees:', b_sees(cid3))
    with db().cursor() as c:
        c.execute("SELECT triage_id, counselor_id, triage_status FROM TriageRecord WHERE client_id = %s ORDER BY triage_id", (cid3,))
        print('  cases:', c.fetchall())
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
