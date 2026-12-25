"""Re-classification and Phase 2 validation accept Mild, Moderate and Severe only. Re-classification changes a
validated case, so the seeded Phase 1 case is validated first (its seeded two-way chat is the consultation)."""
import os
import sys
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_reclassify_test'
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

    cl = app.test_client()
    assert cl.post('/login', json={'email': 'counselor@mindvision.com', 'password': 'counselor123'}).status_code == 200

    # Phase 2 validation on the server (seed triage case 1 belongs to the demo counselor)
    r = cl.post('/api/triage/reclassify/1', json={'risk_level': 'Mild', 'notes': 'test'})
    check('re-classify refuses a case still in Phase 1 (409)', r.status_code == 409, (r.status_code, r.get_json()))
    r = cl.post('/api/triage/1/validate_phase2', json={'confirmed_type': 'Anxiety', 'validated_priority': 'Minimal', 'vital_notes': 'HR 80', 'clinical_notes': 'ok'})
    check('Phase 2 refuses Minimal (400)', r.status_code == 400, (r.status_code, r.get_json()))
    print('   message:', r.get_json().get('error'))
    r = cl.post('/api/triage/1/validate_phase2', json={'confirmed_type': 'Anxiety', 'validated_priority': 'Mild', 'vital_notes': 'HR 80', 'clinical_notes': 'ok'})
    check('Phase 2 accepts Mild', r.status_code == 200 and r.get_json()['validated_priority'] == 'Mild', r.get_json())

    r = cl.post('/api/triage/reclassify/1', json={'risk_level': 'Minimal', 'notes': 'test'})
    check('Minimal is rejected (400)', r.status_code == 400, (r.status_code, r.get_json()))
    print('   message:', r.get_json().get('error'))
    for lvl in ('Mild', 'Moderate', 'Severe'):
        r = cl.post('/api/triage/reclassify/1', json={'risk_level': lvl, 'notes': 'test'})
        check(f'{lvl} is accepted', r.status_code == 200 and r.get_json()['new_risk_level'] == lvl, r.get_json())

    # The dialogs no longer offer Minimal; the demo client is Minimal by default, so the page preselects nothing invalid
    with pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, autocommit=True) as db:
        with db.cursor() as c:
            c.execute("UPDATE Client SET client_risk_level = 'Minimal' WHERE client_id = 1")
    page = cl.get('/client/1').get_data(as_text=True)
    select = page.split('id="reclassifyRiskSelect"')[1].split('</select>')[0]
    check('client page re-classify list has no Minimal', 'Minimal' not in select and select.count('<option') == 3, select)
    dash = cl.get('/counselor_dashboard').get_data(as_text=True)
    select = dash.split('id="modalRiskLevel"')[1].split('</select>')[0]
    check('dashboard re-classify list has no Minimal', 'Minimal' not in select and select.count('<option') == 3, select)
    select = dash.split('id="p2ValidatedPriority"')[1].split('</select>')[0]
    check('dashboard Phase 2 list has no Minimal', 'Minimal' not in select and select.count('<option') == 3, select)
    select = page.split('id="p2DetailValidatedPriority"')[1].split('</select>')[0]
    check('client page Phase 2 list has no Minimal', 'Minimal' not in select and select.count('<option') == 3, select)
    check('Minimal client: no Phase 2 option preselected, so the first (Mild) shows', 'selected' not in select)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
