"""Counselors can read an unassigned intake's assessment history (read-only); other access stays restricted."""
import os
import sys
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_intake_test'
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
    from werkzeug.security import generate_password_hash

    with pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, autocommit=True) as db:
        with db.cursor() as c:
            c.execute("INSERT INTO User (user_full_name, user_email, user_password, user_role) VALUES ('Dr. Second', 'second@test.com', %s, 'Counselor')",
                      (generate_password_hash('second123', method='pbkdf2:sha256'),))
            c.execute("INSERT INTO Counselor (user_id, counselor_specialization) VALUES (%s, 'CBT')", (c.lastrowid,))

    def login(email, pw):
        cl = app.test_client()
        r = cl.post('/login', json={'email': email, 'password': pw})
        assert r.status_code == 200, r.get_json()
        return cl

    c1 = login('counselor@mindvision.com', 'counselor123')
    c2 = login('second@test.com', 'second123')
    admin = login('admin@mindvision.com', 'admin123')

    newc = app.test_client()
    cid = newc.post('/register', json={'name': 'Intake Client', 'email': 'intake@test.com', 'password': 'password123'}).get_json()['client_id']
    newc.post(f'/api/assessments/{cid}', json={'journal': 'I feel hopeless and I want to end my life.'})

    # Before anyone accepts: any counselor can review the intake, read-only
    r = c1.get(f'/api/journals/{cid}')
    j = r.get_json().get('journals') or []
    check('counselor reads unassigned intake history', r.status_code == 200 and len(j) == 1 and j[0]['risk_sentiment_result'] == 'Severe', (r.status_code, r.get_json()))
    check('journal text is decrypted for the reviewer', 'hopeless' in (j[0]['ca_journal'] if j else ''))
    check('second counselor can also review the shared intake', c2.get(f'/api/journals/{cid}').status_code == 200)
    page = c1.get(f'/client/{cid}').get_data(as_text=True)
    check('intake page is read-only (no delete) for counselor', 'const canManageRecords = false;' in page)
    check('intake page still offers Accept case', 'Accept case' in page)
    ca_id = j[0]['ca_id']
    check('counselor cannot delete an intake assessment', c1.post(f'/api/assessments/{ca_id}/delete').status_code == 403)
    check('admin page allows managing records', 'const canManageRecords = true;' in admin.get(f'/client/{cid}').get_data(as_text=True))

    # After counselor 1 accepts: they manage it, counselor 2 loses access
    check('counselor 1 accepts', c1.post(f'/api/accept_client/{cid}').status_code == 200)
    check('accepting counselor can now manage records', 'const canManageRecords = true;' in c1.get(f'/client/{cid}').get_data(as_text=True))
    check('other counselor can no longer read the history', c2.get(f'/api/journals/{cid}').status_code == 403)
    check('other counselor cannot open the client page', c2.get(f'/client/{cid}').status_code == 302)

    # A client already assigned to counselor 1 stays private from counselor 2
    check('assigned client history stays private from other counselors', c2.get('/api/journals/1').status_code == 403)
    check('client cannot read the counselor journals endpoint', newc.get(f'/api/journals/{cid}').status_code == 403)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
