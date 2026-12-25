"""Admin creates counselor accounts; validation and permissions."""
import os
import sys
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_addcounselor_test'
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


try:
    import init_db
    init_db.init_db()
    from app import app

    def login(email, pw):
        cl = app.test_client()
        r = cl.post('/login', json={'email': email, 'password': pw})
        return cl, r

    admin, _ = login('admin@mindvision.com', 'admin123')
    counselor, _ = login('counselor@mindvision.com', 'counselor123')
    client, _ = login('client@mindvision.com', 'client123')

    good = {'name': 'Dr. Nur Aina', 'email': 'Aina@MindVision.com', 'password': 'Start-Pass-2026',
            'phone_number': '012-3456789', 'specialization': 'CBT, anxiety', 'years_experience': '7',
            'qualification': 'MSc Clinical Psychology', 'license_number': 'MY-PSY-0042', 'bio': 'Works with students.'}

    check('dashboard shows Add counselor button', 'onclick="openAddCounselor()"' in admin.get('/admin_dashboard').get_data(as_text=True))
    check('counselor cannot create counselors (403)', counselor.post('/api/admin/counselors', json=good).status_code == 403)
    check('client cannot create counselors (403)', client.post('/api/admin/counselors', json=good).status_code == 403)

    r = admin.post('/api/admin/counselors', json=good)
    body = r.get_json()
    check('admin creates counselor (201)', r.status_code == 201 and body['status'] == 'success', body)
    uid, cid = body.get('user_id'), body.get('counselor_id')

    with db().cursor() as c:
        c.execute("SELECT * FROM User WHERE user_id = %s", (uid,))
        u = c.fetchone()
        c.execute("SELECT * FROM Counselor WHERE counselor_id = %s", (cid,))
        co = c.fetchone()
        c.execute("SELECT COUNT(*) n FROM Notification WHERE user_id = %s AND notification_title = 'Welcome to MindVision'", (uid,))
        welcome = c.fetchone()['n']
        c.execute("SELECT COUNT(*) n FROM SystemIncident WHERE incident_code = %s", (f'AUDIT-USER-{uid}',))
        audit = c.fetchone()['n']
    check('user saved as Active Counselor with lower-cased email', u['user_role'] == 'Counselor' and u['user_account_status'] == 'Active' and u['user_email'] == 'aina@mindvision.com', u)
    check('password stored as PBKDF2-SHA256 hash', u['user_password'].startswith('pbkdf2:sha256') and 'Start-Pass' not in u['user_password'])
    check('counselor details saved', co['counselor_specialization'] == 'CBT, anxiety' and co['counselor_years_experience'] == 7
          and co['counselor_license_number'] == 'MY-PSY-0042' and co['counselor_availability_status'] == 'Available', co)
    check('welcome notification sent', welcome == 1)
    check('audit entry written', audit == 1)
    incidents = admin.get('/api/admin/incidents').get_json()['incidents']
    check('audit entry not shown as a service incident', all(not (i['incident_code'] or '').startswith('AUDIT-') for i in incidents))

    new_cl, r = login('aina@mindvision.com', 'Start-Pass-2026')
    check('new counselor can sign in', r.status_code == 200 and r.get_json()['role'] == 'counselor' and r.get_json()['counselor_id'] == cid, r.get_json())
    check('new counselor reaches their dashboard', new_cl.get('/counselor_dashboard').status_code == 200)
    users = admin.get('/api/admin/users').get_json()['users']
    check('new counselor listed for admin', any(x['user_id'] == uid and x['role'] == 'Counselor' for x in users))
    recs = client.get('/api/matching/recommend/1').get_json()['recommendations']
    rec = [x for x in recs if x['counselor_id'] == cid]
    check('new counselor offered in client matching with experience points', rec and any('7 years of experience' in s for s in rec[0]['match_reasons']), rec)
    r = new_cl.post('/api/user/change_password', json={'old_password': 'Start-Pass-2026', 'new_password': 'MyOwnPass-99'})
    check('new counselor can change the starting password', r.status_code == 200)

    bad_cases = [
        ('duplicate email', {**good}),
        ('duplicate email in other case', {**good, 'email': 'AINA@mindvision.com'}),
        ('missing specialisation', {**good, 'email': 'x1@t.com', 'specialization': ''}),
        ('missing name', {**good, 'email': 'x2@t.com', 'name': '  '}),
        ('short password', {**good, 'email': 'x3@t.com', 'password': 'short'}),
        ('bad email', {**good, 'email': 'not-an-email'}),
        ('years not a number', {**good, 'email': 'x4@t.com', 'years_experience': 'ten'}),
        ('years out of range', {**good, 'email': 'x5@t.com', 'years_experience': 70}),
        ('years as boolean', {**good, 'email': 'x6@t.com', 'years_experience': True}),
        ('name sent as number', {**good, 'email': 'x7@t.com', 'name': 123}),
        ('licence too long', {**good, 'email': 'x8@t.com', 'license_number': 'L' * 101}),
    ]
    for label, payload in bad_cases:
        r = admin.post('/api/admin/counselors', json=payload)
        check(f'rejects {label} (400)', r.status_code == 400, (r.status_code, r.get_json()))
    r = admin.post('/api/admin/counselors', json={**good, 'email': 'opt@t.com', 'years_experience': '', 'qualification': '', 'license_number': '', 'bio': '', 'phone_number': ''})
    check('optional fields can be left empty', r.status_code == 201, r.get_json())
    with db().cursor() as c:
        c.execute("SELECT COUNT(*) n FROM User WHERE user_role = 'Counselor'")
        check('only the two valid accounts were created', c.fetchone()['n'] == 3)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
