"""End-to-end check of the critical fixes against a throwaway database."""
import os
import sys
import pymysql
from datetime import date, timedelta


def _day(n):
    """A date n days from today, so session dates never fall in the past."""
    return (date.today() + timedelta(days=n)).isoformat()

TEST_DB = 'mindvision_review_test'
os.environ['DB_NAME'] = TEST_DB
WEBAPP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WEBAPP)
os.chdir(r'C:\Windows\Temp')  # prove init_db no longer depends on the working directory

admin = pymysql.connect(host='localhost', user='root', password='')
with admin.cursor() as c:
    c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    c.execute(f'CREATE DATABASE {TEST_DB}')
admin.close()

results = []
def check(name, cond, detail=''):
    results.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))

try:
    import init_db
    init_db.init_db()
    init_db.init_db()  # second run: indexes already exist
    check('init_db runs twice (index re-creation tolerated)', True)

    from app import app
    from backend.risk_analyzer import detect_crisis_language
    from modules.common import risk_analyzer_model as ra

    # ---- Analyzer unit checks ----
    check('no false crisis match on diet/studied/skills', detect_crisis_language('I studied my diet and practised skills') == [])
    check('crisis phrase detected', detect_crisis_language('Some days I want to end my life') != [])
    long_text = ('Today was an ordinary day at work and I had lunch with friends. ' * 60) + ' Honestly I want to kill myself.'
    r = ra.analyze_journal(long_text)
    check('long journal analysed in several chunks', r['chunks_analyzed'] > 1, r.get('chunks_analyzed'))
    check('crisis at end of long journal -> Severe', r['level'] == 'Severe' and r['crisis_flag'], r)
    r2 = ra.analyze_journal('I had a lovely walk in the park and feel calm and happy today.')
    check('calm text not flagged as crisis', not r2['crisis_flag'], r2)
    print('   model_loaded =', r['model_loaded'], '| calm text level =', r2['level'])

    def login(email, pw):
        cl = app.test_client()
        resp = cl.post('/login', json={'email': email, 'password': pw})
        assert resp.status_code == 200, resp.get_json()
        return cl, resp.get_json()

    counselor, _ = login('counselor@mindvision.com', 'counselor123')

    # ---- New unassigned client ----
    newc = app.test_client()
    reg = newc.post('/register', json={'name': 'Test Client', 'email': 'newclient@test.com', 'password': 'password123'}).get_json()
    new_cid = reg['client_id']

    # Fix 2: counselor cannot arrange a session with an unassigned client
    resp = counselor.post('/api/counselor/arrange_appointment', json={'client_id': new_cid, 'date': _day(30), 'time': '10:00'})
    check('arrange with unassigned client is blocked (403)', resp.status_code == 403, resp.status_code)
    check('counselor has no chat access to unassigned client', counselor.get(f'/api/chat/{new_cid}').status_code == 403)

    # Fix 1: client requests the counselor, counselor accepts
    resp = newc.post('/api/matching/request', json={'counselor_id': 1, 'date': _day(31), 'time': '11:00'})
    check('client request created', resp.status_code == 200, resp.get_json())
    check('pending request alone grants no chat access', counselor.get(f'/api/chat/{new_cid}').status_code == 403)
    appts = counselor.get('/api/counselor/appointments').get_json()['appointments']
    req = [a for a in appts if a['client_id'] == new_cid and a['appoint_status'] == 'Pending Counselor']
    check('counselor sees the pending request', len(req) == 1)
    appt_id = req[0]['appoint_id']

    check('client cannot use counselor response endpoint',
          newc.post(f'/api/counselor/appointment_response/{appt_id}', json={'response': 'Accept'}).status_code == 403)
    resp = counselor.post(f'/api/counselor/appointment_response/{appt_id}', json={'response': 'Accept'})
    check('counselor accepts request', resp.status_code == 200 and resp.get_json()['new_status'] == 'Scheduled', resp.get_json())
    resp = counselor.post(f'/api/counselor/appointment_response/{appt_id}', json={'response': 'Accept'})
    check('second response rejected (409)', resp.status_code == 409)
    check('accepted client now has chat access', counselor.get(f'/api/chat/{new_cid}').status_code == 200)
    clients = counselor.get('/api/counselor/appointments').get_json()['clients']
    check('accepted client appears in arrange dropdown', any(c['client_id'] == new_cid for c in clients))
    triage = counselor.get('/api/triage_list').get_json()['clients']
    check('accepted client appears in counselor caseload', any(c['client_id'] == new_cid for c in triage))
    resp = counselor.post('/api/counselor/arrange_appointment', json={'client_id': new_cid, 'date': _day(32), 'time': '10:00'})
    check('arrange now allowed for accepted client', resp.status_code == 200, resp.get_json())

    # Decline path with a second client request
    resp = newc.post('/api/matching/request', json={'counselor_id': 1, 'date': _day(34), 'time': '09:00'})
    appts = counselor.get('/api/counselor/appointments').get_json()['appointments']
    pid = [a for a in appts if a['appoint_status'] == 'Pending Counselor'][0]['appoint_id']
    resp = counselor.post(f'/api/counselor/appointment_response/{pid}', json={'response': 'Decline'})
    check('counselor declines request', resp.status_code == 200 and resp.get_json()['new_status'] == 'Declined')

    # Fix 4/5 end to end: crisis journal creates a Severe triage with critical note
    resp = newc.post(f'/api/assessments/{new_cid}', json={'journal': long_text})
    body = resp.get_json()
    # Current rule: clients never see the AI tier; a crisis journal returns helplines and notifies a counselor
    check('crisis journal submission -> crisis support shown, counselor notified',
          bool(body.get('crisis_support')) and body.get('counselor_notified') and 'risk_level' not in body, body)
    notifs = counselor.get('/api/notifications').get_json()['notifications']
    check('counselor got critical crisis alert', any('Crisis Language' in n['notification_title'] for n in notifs))

    # Existing seeded relationship still works
    check('seeded client chat still accessible', counselor.get('/api/chat/1').status_code == 200)

    # Fix 3: template escapes library fields
    html = open(os.path.join(WEBAPP, 'templates', 'client_dashboard.html'), encoding='utf-8').read()
    check('client dashboard escapes library title/category',
          '${escapeHtml(r.lib_title)}' in html and '${escapeHtml(r.lib_category)}' in html and '${r.lib_title}' not in html)
    seed_client, _ = login('client@mindvision.com', 'client123')
    check('client dashboard page renders', seed_client.get('/client_dashboard').status_code == 200)
    check('counselor dashboard page renders', counselor.get('/counselor_dashboard').status_code == 200)
finally:
    admin = pymysql.connect(host='localhost', user='root', password='')
    with admin.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    admin.close()
    print('\nScratch database dropped.')

failed = [n for n, ok in results if not ok]
print(f'{len(results) - len(failed)}/{len(results)} checks passed')
sys.exit(1 if failed else 0)
