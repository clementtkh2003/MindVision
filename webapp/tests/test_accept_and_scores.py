"""Accept-case button visibility and assessment scores, on a throwaway database."""
import os
import sys
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_accept_test'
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

    counselor = login('counselor@mindvision.com', 'counselor123')
    admin = login('admin@mindvision.com', 'admin123')

    newc = app.test_client()
    cid = newc.post('/register', json={'name': 'Intake Client', 'email': 'intake@test.com', 'password': 'password123'}).get_json()['client_id']
    newc.post(f'/api/assessments/{cid}', json={'journal': 'I feel hopeless and I want to end my life.'})
    newc.post(f'/api/assessments/phq9/{cid}', json={'answers': [2, 2, 1, 1, 2, 1, 1, 1, 0]})

    page = counselor.get(f'/client/{cid}').get_data(as_text=True)
    check('unowned pending intake shows Accept case to counselor', 'Accept case' in page)
    check('admin never sees Accept case', 'Accept case' not in admin.get(f'/client/{cid}').get_data(as_text=True))

    rows = counselor.get('/api/triage_list').get_json()['clients']
    row = [r for r in rows if r['client_id'] == cid][0]
    check('triage list reports no owner for the intake', row['triage_counselor_id'] is None and row['user_triage_status'] == 'Pending Validation', row)

    check('accept succeeds', counselor.post(f'/api/accept_client/{cid}').status_code == 200)

    journals = counselor.get(f'/api/journals/{cid}').get_json()['journals']
    j = [x for x in journals if x['ca_type'] == 'NLP_Journal'][0]
    p = [x for x in journals if x['ca_type'] == 'PHQ-9'][0]
    check('journal has its triage level and no risk index (types only since 13 Dec 2026)', j['risk_score'] is None and j['risk_sentiment_result'] == 'Severe', j)
    check('PHQ-9 has total score and tier', p['ca_total_score'] == 11 and p['risk_sentiment_result'] in ('Moderate', 'Severe'), p)
    page = counselor.get(f'/client/{cid}').get_data(as_text=True)
    check('accepted case hides Accept case', 'Accept case' not in page)
    row = [r for r in counselor.get('/api/triage_list').get_json()['clients'] if r['client_id'] == cid][0]
    check('triage list now reports the owner', row['triage_counselor_id'] == 1, row)

    tid = row['triage_id']
    counselor.post(f'/api/chat/{cid}', json={'message': 'Hello, I have read your check-in.'})
    newc.post(f'/api/chat/{cid}', json={'message': 'Thank you.'})
    r = counselor.post(f'/api/triage/{tid}/validate_phase2', json={'confirmed_type': 'Depression', 'validated_priority': 'Severe', 'vital_notes': 'HR 98', 'clinical_notes': 'Reviewed'})
    check('phase 2 validation succeeds', r.status_code == 200, r.get_json())
    check('validated case hides Accept case', 'Accept case' not in counselor.get(f'/client/{cid}').get_data(as_text=True))
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
