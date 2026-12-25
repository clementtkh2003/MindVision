"""Fixes from the button-by-button check of every page (17 Dec 2026).

- The client record has an "Archive case" button (the route existed but no page called it): shown to the case's
  counselor or an admin, disabled for a Severe case until Phase 2, and it closes the case.
- The triage queue offers Triage notes and the video call only on a case the counselor owns (an unaccepted
  intake answered 403 / redirected), using the row's new `owns_case`.
- The library has a filter for the "General Well-being" topic that the add form offers.
- "Find a specialist" keeps a name when its text is hidden on small screens.
- The admin activity log shows the server start in local time, like its other rows.
- (25 Dec 2026) The change-password form asks for 8 characters, as the server does; a counselor's blank profile
  details read "Not provided" instead of a made-up qualification; the admin log says a journal opened a triage case
  only for a saved level of Moderate or Severe (older entries carry Low, Medium or Minimal without a case).
Run: cd webapp && venv/Scripts/python.exe tests/test_button_check_fixes.py
"""
import os
import re
import sys
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_button_fixes_test'
os.environ['DB_NAME'] = TEST_DB
os.environ['MV_SKIP_EMAIL_VERIFICATION'] = '1'
WEBAPP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WEBAPP)
os.chdir(WEBAPP)

root = pymysql.connect(host='localhost', user='root', password='')
with root.cursor() as c:
    c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    c.execute(f'CREATE DATABASE {TEST_DB}')
root.close()

results = []
CRISIS = "I have felt hopeless for weeks and sometimes I want to kill myself. I do not know who to talk to."
VALID = {'confirmed_type': 'Depression', 'validated_priority': 'Moderate', 'vital_notes': 'HR 80',
         'clinical_notes': 'Safety plan agreed'}


def check(name, cond, detail=''):
    results.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))


def sql(query, args=()):
    with pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, autocommit=True,
                         cursorclass=pymysql.cursors.DictCursor) as d, d.cursor() as c:
        c.execute(query, args)
        return c.fetchall()


try:
    import init_db
    init_db.init_db()
    from app import app

    def login(email, pw):
        cl = app.test_client()
        assert cl.post('/login', json={'email': email, 'password': pw}).status_code == 200, email
        return cl

    A = login('counselor@mindvision.com', 'counselor123')
    admin = login('admin@mindvision.com', 'admin123')

    def row_for(cl, cid):
        rows = [x for x in cl.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid]
        return rows[0] if rows else {}

    X = app.test_client()
    cid = X.post('/register', json={'name': 'Client X', 'email': 'x@test.com', 'password': 'password123'}).get_json()['client_id']
    X.post(f'/api/assessments/{cid}', json={'journal': CRISIS})

    # ---- Queue rows: notes and video only on an owned case
    row = row_for(A, cid)
    check('unaccepted intake: owns_case is false', row.get('owns_case') is False, row)
    dash = A.get('/counselor_dashboard').get_data(as_text=True)
    check('dashboard draws Triage notes and video only when owns_case',
          '${client.owns_case ? `' in dash and dash.index('${client.owns_case ? `') < dash.index('/video_consult/${client.client_id}')
          and dash.index('${client.owns_case ? `') < dash.index('openTriageNotesModalForClient(${client.client_id})'))
    check('... because the notes route refuses an unaccepted intake (403)',
          A.post(f"/api/triage/{row['triage_id']}/notes", json={'notes': 'x'}).status_code == 403)
    page = A.get(f'/client/{cid}').get_data(as_text=True)
    check('unaccepted intake: no Archive case button', 'Archive case' not in page)

    A.post(f'/api/accept_client/{cid}')
    row = row_for(A, cid)
    tid = row['triage_id']
    check('the crisis journal opened a Severe case', sql('SELECT triage_priority FROM TriageRecord WHERE triage_id = %s', (tid,))[0]['triage_priority'] == 'Severe')
    check('accepted case: owns_case is true', row.get('owns_case') is True, row)
    check('admin row: owns_case is true for a case with a counselor', row_for(admin, cid).get('owns_case') is True)

    # ---- Archive button on the client record
    page = A.get(f'/client/{cid}').get_data(as_text=True)
    btn = re.search(r'<button[^>]*>\s*<i class="ti ti-archive"[^>]*></i>Archive case</button>', page)
    check('Severe case in Phase 1: Archive case shown disabled with the reason',
          btn and 'disabled' in btn.group(0) and 'Complete Phase 2 validation before archiving a Severe case' in btn.group(0),
          btn.group(0) if btn else 'no button')
    check('... and the server refuses it (409)', A.post(f'/api/triage/archive/{tid}').status_code == 409)

    A.post(f'/api/chat/{cid}', json={'message': 'Hello, can we talk?'})
    X.post(f'/api/chat/{cid}', json={'message': 'Yes please.'})
    check('Phase 2 after a two-way chat', A.post(f'/api/triage/{tid}/validate_phase2', json=VALID).status_code == 200)
    page = A.get(f'/client/{cid}').get_data(as_text=True)
    btn = re.search(r'<button[^>]*>\s*<i class="ti ti-archive"[^>]*></i>Archive case</button>', page)
    check('validated case: Archive case enabled', btn and 'disabled' not in btn.group(0)
          and f'archiveCase({tid})' in btn.group(0), btn.group(0) if btn else 'no button')
    check('archive script posts to the archive route and returns to the dashboard',
          '/api/triage/archive/${triageId}' in page and '"/counselor_dashboard"' in page)
    page_admin = admin.get(f'/client/{cid}').get_data(as_text=True)
    check('admin sees Archive case too and returns to the admin dashboard',
          f'archiveCase({tid})' in page_admin and '"/admin_dashboard"' in page_admin)

    other = app.test_client()
    other.post('/register', json={'name': 'Other', 'email': 'o@test.com', 'password': 'password123'})
    check('another client cannot open the record', other.get(f'/client/{cid}').status_code in (302, 403))

    r = A.post(f'/api/triage/archive/{tid}')
    check('archiving the validated case works', r.status_code == 200, r.get_json())
    check('case is Archived', sql('SELECT triage_status FROM TriageRecord WHERE triage_id = %s', (tid,))[0]['triage_status'] == 'Archived')
    check('archived case leaves the queue', row_for(A, cid) == {})
    page = admin.get(f'/client/{cid}').get_data(as_text=True)
    check('archived case: no Archive case button', 'Archive case' not in page)

    # ---- Library, dashboard button name, admin log time
    lib = X.get('/library').get_data(as_text=True)
    check("library: General Well-being topic filter", "filterCategory('General Well-being', this)" in lib)
    cdash = X.get('/client_dashboard').get_data(as_text=True)
    m = re.search(r'<button id="aiMatchBtn"[^>]*>', cdash)
    check('Find a specialist button has a name on small screens', m and 'aria-label="Find a specialist"' in m.group(0),
          m.group(0) if m else 'no button')
    logs = admin.get('/api/admin/logs')
    text = logs.get_data(as_text=True)
    start = re.search(r'"timestamp":\s*"([^"]*)"[^}]*Server process started|Server process started[^}]*"timestamp":\s*"([^"]*)"', text)
    stamp = start and (start.group(1) or start.group(2))
    check('admin log: server start in local time like the other rows (no "(UTC)", no microseconds)',
          logs.status_code == 200 and 'Server process started.' in text and stamp
          and re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d', stamp), stamp)

    # ---- Profile page and journal log lines (25 Dec 2026)
    prof = X.get('/profile').get_data(as_text=True)
    check('change-password form asks for 8 characters, like the server',
          'at least 8 characters' in prof and prof.count('minlength="8"') == 2 and 'minlength="6"' not in prof)
    r = X.post('/api/user/change_password', json={'old_password': 'password123', 'new_password': 'seven77'})
    check('server refuses a 7-character password', r.status_code == 400, r.get_json())

    sql("UPDATE Counselor SET counselor_specialization = NULL, counselor_qualification = NULL, counselor_bio = NULL WHERE counselor_id = 1")
    prof = A.get('/profile').get_data(as_text=True)
    shown = re.findall(r'info-value"[^>]*>([^<]*)<', prof)
    check('blank counselor details read "Not provided", never an invented qualification',
          shown[-3:] == ['Not provided'] * 3 and not re.search('Clinical Psychologist|Licensed specialist|General Therapy', prof), shown)
    sql("UPDATE Counselor SET counselor_qualification = 'MSc Counselling' WHERE counselor_id = 1")
    check('a filled qualification is shown', 'MSc Counselling' in A.get('/profile').get_data(as_text=True))

    ca = sql("SELECT ca_id FROM ClinicalAssessment WHERE client_id = %s AND ca_type = 'NLP_Journal'", (cid,))[0]['ca_id']
    for level, outcome in (('Severe', 'triage case opened [Severe]'), ('Moderate', 'triage case opened [Moderate]'),
                           ('Medium', 'no triage case'), ('Low', 'no triage case'), ('Minimal', 'no triage case'), (None, 'no triage case')):
        sql('UPDATE AIRiskProfile SET risk_sentiment_result = %s WHERE ca_id = %s', (level, ca))
        lines = [l['message'] for l in admin.get('/api/admin/logs').get_json()['logs'] if f'AI journal check #{ca} ' in l['message']]
        check(f'admin log: a journal saved as {level} reads "{outcome}"', len(lines) == 1 and lines[0].endswith(outcome + '.'), lines)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
