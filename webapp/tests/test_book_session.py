"""Book a session: client with a counselor requests one; client without one is sent to matching."""
import os
import sys
import pymysql
from datetime import date, timedelta

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_book_test'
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


try:
    import init_db
    init_db.init_db()
    from app import app

    def login(email, pw):
        cl = app.test_client()
        r = cl.post('/login', json={'email': email, 'password': pw})
        assert r.status_code == 200, r.get_json()
        return cl

    client = login('client@mindvision.com', 'client123')
    counselor = login('counselor@mindvision.com', 'counselor123')

    page = client.get('/client_dashboard').get_data(as_text=True)
    check('dashboard has Book a session button', 'onclick="openBookSession()"' in page)
    check('client with counselor gets the booking window', 'id="bookSessionModal"' in page and 'const assignedCounselorId = 1;' in page)
    check('booking window names the counselor', 'your counselor, <strong>Dr. Smith</strong>' in page)

    day = (date.today() + timedelta(days=3)).isoformat()
    r = client.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '14:30'})
    check('request to own counselor succeeds', r.status_code == 200 and r.get_json()['status'] == 'success', r.get_json())
    appts = client.get('/api/client/appointments').get_json()['appointments']
    mine = [a for a in appts if a['appoint_date'] == day]
    check('client sees it as Pending Counselor', len(mine) == 1 and mine[0]['appoint_status'] == 'Pending Counselor' and mine[0]['can_cancel'], mine)
    capp = counselor.get('/api/counselor/appointments').get_json()['appointments']
    req = [a for a in capp if a['appoint_date'] == day and a['appoint_status'] == 'Pending Counselor']
    check('counselor sees the request', len(req) == 1)
    notes = counselor.get('/api/notifications').get_json()['notifications']
    check('counselor notification gives date and time',
          any(n['notification_title'] == 'New Appointment Request' and f'{day} at 14:30' in n['notification_message'] for n in notes))
    r = counselor.post(f"/api/counselor/appointment_response/{req[0]['appoint_id']}", json={'response': 'Accept'})
    check('counselor can accept it', r.status_code == 200 and r.get_json()['new_status'] == 'Scheduled', r.get_json())
    r = client.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '14:45'})
    check('overlapping request is refused (409)', r.status_code == 409, r.get_json())

    newc = app.test_client()
    newc.post('/register', json={'name': 'No Counselor', 'email': 'none@test.com', 'password': 'password123'})
    page = newc.get('/client_dashboard').get_data(as_text=True)
    check('client without counselor: button present, sent to matching',
          'onclick="openBookSession()"' in page and 'const assignedCounselorId = null;' in page and 'id="bookSessionModal"' not in page)
    check('client without counselor still has Find a specialist', 'id="aiMatchBtn"' in page)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
