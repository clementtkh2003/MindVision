"""Suspended clients and archived cases leave the counselor's working lists."""
import os
import sys
import pymysql
from datetime import date, timedelta

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_suspend_test'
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
    A = login('counselor@mindvision.com', 'counselor123')

    def register(name, email):
        cl = app.test_client()
        r = cl.post('/register', json={'name': name, 'email': email, 'password': 'password123'}).get_json()
        return cl, r['client_id'], r['user_id']

    def queue(cl):
        return {x['client_id']: x for x in cl.get('/api/triage_list').get_json()['clients']}

    def set_status(uid, status):
        return admin.post(f'/api/admin/user/{uid}/status', json={'status': status}).status_code

    # P: A's client
    pc, pid, puid = register('Client P', 'p@test.com')
    pc.post(f'/api/assessments/{pid}', json={'journal': CRISIS})
    A.post(f'/api/accept_client/{pid}')
    day = (date.today() + timedelta(days=4)).isoformat()
    r = pc.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '11:00'})
    check('setup: P sends a session request', r.status_code == 200, r.get_json())
    check('active client is in the queue', pid in queue(A))
    check('active client can be invited', any(x['client_id'] == pid for x in A.get('/api/counselor/appointments').get_json()['clients']))

    check('admin suspends P', set_status(puid, 'Suspended') == 200)
    check('suspended client leaves the counselor queue', pid not in queue(A))
    adm = queue(admin)
    check('admin still sees the client, marked Suspended', pid in adm and adm[pid]['account_status'] == 'Suspended', adm.get(pid))
    data = A.get('/api/counselor/appointments').get_json()
    check('suspended client is not offered for invitations', all(x['client_id'] != pid for x in data['clients']))
    reqs = [a for a in data['appointments'] if a['client_id'] == pid and a['appoint_status'] == 'Pending Counselor']
    check('their pending request is hidden', reqs == [], reqs)
    r = A.post('/api/counselor/arrange_appointment', json={'client_id': pid, 'date': day, 'time': '15:00'})
    check('inviting a suspended client is refused (409)', r.status_code == 409, r.get_json())
    with db().cursor() as c:
        c.execute("SELECT appoint_id FROM Appointment WHERE client_id = %s AND appoint_status = 'Pending Counselor'", (pid,))
        aid = c.fetchone()['appoint_id']
    r = A.post(f'/api/counselor/appointment_response/{aid}', json={'response': 'Accept'})
    check('accepting a suspended client\'s request is refused (409)', r.status_code == 409, r.get_json())
    page = A.get(f'/client/{pid}').get_data(as_text=True)
    check('client page shows Account suspended badge', 'Account suspended' in page)

    check('admin reactivates P', set_status(puid, 'Active') == 200)
    check('reactivated client is back in the queue', pid in queue(A))
    check('reactivated client has no suspended badge', 'Account suspended' not in A.get(f'/client/{pid}').get_data(as_text=True))

    # Q: unassigned intake of a suspended client
    qc, qid, quid = register('Client Q', 'q@test.com')
    qc.post(f'/api/assessments/{qid}', json={'journal': CRISIS})
    check('unassigned intake is in the shared queue', qid in queue(A))
    set_status(quid, 'Deactivated')
    check('deactivated intake leaves the shared queue', qid not in queue(A))
    r = A.post(f'/api/accept_client/{qid}')
    check('accepting a deactivated client is refused (409)', r.status_code == 409, r.get_json())
    check('no Accept case button for a deactivated client', 'Accept case' not in A.get(f'/client/{qid}').get_data(as_text=True))

    # R: archived case leaves the queue
    rc, rid, ruid = register('Client R', 'r@test.com')
    rc.post(f'/api/assessments/{rid}', json={'journal': CRISIS})
    A.post(f'/api/accept_client/{rid}')
    tid = queue(A)[rid]['triage_id']
    A.post(f'/api/chat/{rid}', json={'message': 'Hello, I read your journal.'})
    rc.post(f'/api/chat/{rid}', json={'message': 'Thank you.'})
    A.post(f'/api/triage/{tid}/validate_phase2', json={'confirmed_type': 'Depression', 'validated_priority': 'Moderate', 'vital_notes': 'ok', 'clinical_notes': 'ok'})
    check('validated case stays in the queue', rid in queue(A))
    A.post(f'/api/triage/archive/{tid}')
    check('archived case leaves the queue', rid not in queue(A))
    check('admin still sees the archived client', rid in queue(admin))
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
