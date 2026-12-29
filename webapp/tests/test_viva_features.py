"""Viva feedback features: confirm password, email verification, forgot password,
live dashboard summary, triage history. Email verification is ON (real flow)."""
import os
import re
import sys
import time
import pymysql
from datetime import date, timedelta

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_viva_test'
os.environ['DB_NAME'] = TEST_DB
os.environ.pop('MV_SKIP_EMAIL_VERIFICATION', None)
WEBAPP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WEBAPP)
os.chdir(WEBAPP)
OUTBOX = os.path.join(WEBAPP, 'dev_mail_outbox.log')
RUN = str(int(time.time()))[-6:]   # unique emails so the shared dev outbox can't mix runs up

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


def latest_code(email, kind='verification'):
    """The newest code mailed to this address (dev outbox)."""
    text = open(OUTBOX, encoding='utf-8').read() if os.path.exists(OUTBOX) else ''
    blocks = [b for b in text.split('=== ') if f'To: {email}\n' in b and kind in b]
    if not blocks:
        return None
    m = re.search(r'code is (\d{6})', blocks[-1])
    return m.group(1) if m else None


def mails_to(email):
    text = open(OUTBOX, encoding='utf-8').read() if os.path.exists(OUTBOX) else ''
    return text.count(f'To: {email}\n')


CRISIS = 'I feel hopeless and I want to end my life.'

try:
    import init_db
    init_db.init_db()
    from app import app
    import migrate_db
    from modules import auth_module
    check('verification is required in this run', auth_module.EMAIL_VERIFICATION_REQUIRED)

    conn = pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, cursorclass=pymysql.cursors.DictCursor)
    check('migration on an up-to-date database changes nothing', migrate_db.ensure_schema(conn) == [])
    conn.close()

    def login(cl, email, pw):
        return cl.post('/login', json={'email': email, 'password': pw})

    # ================= 1. Registration: confirm password + email verification
    email = f'viva{RUN}@test.com'
    c1 = app.test_client()
    r = c1.post('/register', json={'name': 'Viva Client', 'email': email, 'password': 'Password-1', 'confirm_password': 'Password-2'})
    check('mismatched confirm password is refused (400)', r.status_code == 400 and 'match' in r.get_json()['message'], r.get_json())
    r = c1.post('/register', json={'name': 'Viva Client', 'email': email, 'password': 'Password-1', 'confirm_password': 'Password-1'})
    body = r.get_json()
    check('registration asks for email verification', r.status_code == 200 and body['verification_required'], body)
    check('... and says that no email was sent and where the code is', not body['email_sent'] and 'dev_mail_outbox.log' in body['message'], body)
    check('registration does not sign the client in', c1.get('/client_dashboard').status_code == 302)
    check('a 6-digit code was emailed', latest_code(email) is not None)
    from modules import auth_module as am
    TABLES = ('User', 'Client', 'AuthCode', 'Notification', 'EmailOutbox')

    def saved():
        with db().cursor() as c:
            counts = []
            for t in TABLES:
                c.execute(f'SELECT COUNT(*) AS n FROM {t}')
                counts.append(c.fetchone()['n'])
            return counts

    def saved_account(address):
        with db().cursor() as c:
            c.execute("""SELECT u.*, c.client_id, c.client_age_group, c.client_gender, c.client_employment_status, c.client_emergency_contact,
                                c.client_demographics_completed FROM User u JOIN Client c ON c.user_id = u.user_id WHERE u.user_email = %s""", (address,))
            return list(c.fetchall())

    check('after step 1 the database holds nothing about the client', saved_account(email) == [], saved_account(email))
    held = [v for v in am._signups.values() if v['email'] == email]
    check('... the server only keeps the address and a hash of the code, in memory',
          len(held) == 1 and set(held[0]) == {'email', 'code_hash', 'sent_at', 'attempts', 'verified'}
          and held[0]['code_hash'].startswith('pbkdf2:sha256') and latest_code(email) not in held[0]['code_hash'], held)
    empty = saved()

    # ---- Which emails are really sent (a fake mail server; nothing leaves this computer)
    import smtplib
    from backend import mail_service
    posted, real = [], (mail_service._settings, smtplib.SMTP)

    class FakeSMTP:
        def __init__(self, host, port, timeout=None): self.args = (host, port)
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, context=None): pass
        def login(self, user, password):
            if password != 'abcdefghijklmnop': raise smtplib.SMTPAuthenticationError(535, b'refused')
        def send_message(self, msg): posted.append((self.args, msg['To'], msg['Subject']))
    account = {'MAIL_SERVER': 'smtp.gmail.com', 'MAIL_PORT': '587', 'MAIL_USERNAME': 'sender@gmail.com', 'MAIL_PASSWORD': ''}
    mail_service._settings, smtplib.SMTP = (lambda: dict(account)), FakeSMTP
    try:
        check('an account without a password counts as not set up', not mail_service.is_configured() and mail_service.kept_in_file('someone@gmail.com'))
        account['MAIL_PASSWORD'] = 'abcdefghijklmnop'
        check('with a password a real address is mailed, demo and test ones are not', not mail_service.kept_in_file('someone@gmail.com')
              and all(mail_service.kept_in_file(a) for a in ('client@mindvision.com', 'A@Test.com', 'x@mail.example.com', 'x@clinic.test'))
              and not mail_service.kept_in_file('x@mytest.com'))
        real_mail = f'viva{RUN}real@gmail.com'
        r = app.test_client().post('/register', json={'name': 'Real Mail', 'email': real_mail, 'password': 'Password-1', 'confirm_password': 'Password-1'})
        check('registration then sends the code to that address', r.get_json()['email_sent'] and 'We sent' in r.get_json()['message']
              and [(p[0], p[1]) for p in posted] == [(('smtp.gmail.com', 587), real_mail)], (r.get_json(), posted))
        check('... and writes nothing to the outbox file', latest_code(real_mail) is None)
        account['MAIL_PASSWORD'] = 'wrong'
        r = app.test_client().post('/register', json={'name': 'Real Mail', 'email': 'b' + real_mail, 'password': 'Password-1', 'confirm_password': 'Password-1'})
        check('a refused mail account is reported, not hidden', not r.get_json()['email_sent'] and 'could not be sent' in r.get_json()['message'], r.get_json())
    finally:
        mail_service._settings, smtplib.SMTP = real
    os.environ.update(MAIL_SERVER='smtp.gmail.com', MAIL_USERNAME='s@gmail.com', MAIL_PASSWORD='abcd efgh\u00a0ijkl mnop')
    check("Google's spaces in an app password are ignored", mail_service._settings()['MAIL_PASSWORD'] == 'abcdefghijklmnop')
    for k in ('MAIL_SERVER', 'MAIL_USERNAME', 'MAIL_PASSWORD'): del os.environ[k]

    def later(minutes, address=email):
        for v in am._signups.values():
            if v['email'] == address: v['sent_at'] -= minutes * 60
        if address in am._code_sent_at: am._code_sent_at[address] -= minutes * 60

    details = {'name': 'Viva Client', 'email': email, 'password': 'Password-1', 'confirm_password': 'Password-1',
               'phone_number': '+60 12-555 0100', 'emergency_contact': 'Ann, +60 12-555 0101'}
    answers = {'age_group': '18–24', 'gender': 'Female', 'employment_status': 'Student', 'demographics_completed': True}
    verify = lambda cl, code, address=email: cl.post('/api/auth/verify_email', json={'email': address, 'code': code})
    finish = lambda cl, **extra: cl.post('/api/auth/complete_registration', json={**details, **answers, **extra})

    check('signing in before the sign-up is finished is refused (401)', login(c1, email, 'Password-1').status_code == 401)
    r = c1.post('/register', json=details)
    check('step 1 again at once (Back, then Continue) keeps the code already sent', r.status_code == 200 and mails_to(email) == 1, r.get_json())
    r = app.test_client().post('/register', json=details)
    check('another browser cannot have a second code sent within a minute (429)', r.status_code == 429 and mails_to(email) == 1, r.get_json())
    r = finish(c1)
    check('the last step is refused before the code is entered (409)', r.status_code == 409 and r.get_json()['restart'] and saved_account(email) == [], r.get_json())
    check('verify rejects a code that is not 6 digits', verify(c1, '12ab').status_code == 400)
    check('verify rejects a code sent as a number (400)', verify(c1, 123456).status_code == 400)
    good = latest_code(email)
    check('the code only works in the browser that started the sign-up', verify(app.test_client(), good).status_code == 409)
    wrong = '000000' if good != '000000' else '111111'
    msgs = [verify(c1, wrong).get_json()['message'] for _ in range(5)]
    check('wrong codes count down the attempts', '4 attempts left' in msgs[0] and 'Too many' in msgs[-1], msgs)
    check('after 5 wrong tries even the right code is refused', verify(c1, good).status_code == 400)
    r = c1.post('/api/auth/resend_code', json={'email': email})
    check('resend within a minute is refused and sends nothing (429)', r.status_code == 429 and mails_to(email) == 1, r.get_json())
    c1.post('/register', json={**details, 'email': 'typo.' + email})
    r = c1.post('/register', json=details)
    check('changing the address and back does not skip that minute', r.status_code == 429 and mails_to(email) == 1, r.get_json())
    later(2)
    r = c1.post('/register', json=details)
    check('a new code replaces the old one', r.status_code == 200 and mails_to(email) == 2 and (verify(c1, good).status_code == 400 or good == latest_code(email)))
    later(2)
    r = c1.post('/api/auth/resend_code', json={'email': email})
    check('resend after a minute sends a new code', r.status_code == 200 and mails_to(email) == 3, r.get_json())
    later(16)
    r = verify(c1, latest_code(email))
    check('an expired code is refused', r.status_code == 400 and 'expired' in r.get_json()['message'], r.get_json())
    c1.post('/api/auth/resend_code', json={'email': email})
    r = verify(c1, latest_code(email))
    check('the right code verifies the address', r.status_code == 200, r.get_json())
    check('still nothing in the database after the code is accepted', saved_account(email) == [] and saved() == empty, (saved(), empty))
    check('... and still not signed in', c1.get('/client_dashboard').status_code == 302)
    check('a verified sign-up cannot be finished for another address (409)', finish(c1, email='someone.else@test.com').status_code == 409)
    check('invalid answers are refused at the last step', finish(c1, age_group='200').status_code == 400 and saved_account(email) == [])
    r = finish(c1)
    row = saved_account(email)
    check('the last step creates the account with everything entered', r.status_code == 200 and len(row) == 1 and row[0]['user_email_verified'] == 1
          and (row[0]['client_age_group'], row[0]['client_gender'], row[0]['client_employment_status']) == ('18–24', 'Female', 'Student')
          and row[0]['user_phone_number'] == details['phone_number'] and row[0]['client_emergency_contact'] == details['emergency_contact']
          and row[0]['client_demographics_completed'] == 1, (r.get_json(), row))
    check('... and signs the client in', c1.get('/client_dashboard').status_code == 200)
    cid = r.get_json()['client_id']
    check('pressing Finish twice does not create a second account', finish(c1).status_code == 409 and len(saved_account(email)) == 1)
    check('the client can sign in with the password from step 1', login(app.test_client(), email, 'Password-1').status_code == 200)
    r = app.test_client().post('/register', json=details)
    check('a finished account does block its address', r.status_code == 400 and 'already exists' in r.get_json()['message'], r.get_json())

    left = app.test_client()
    left_mail = f'left{RUN}@test.com'
    left.post('/register', json={**details, 'email': left_mail})
    verify(left, latest_code(left_mail), left_mail)
    later(61, left_mail)
    r = finish(left, email=left_mail)
    check('a sign-up left for an hour is dropped (409)', r.status_code == 409 and r.get_json()['restart']
          and not any(v['email'] == left_mail for v in am._signups.values()) and saved_account(left_mail) == [], r.get_json())
    r = left.post('/register', json={**details, 'email': left_mail})
    check('... and the same address can start again', r.status_code == 200, r.get_json())

    # A sign-up left unfinished by the old version, which saved the account at step 1
    old_mail = f'old{RUN}@test.com'
    with db().cursor() as c:
        c.execute("INSERT INTO User (user_full_name, user_email, user_password, user_role, user_account_status, user_email_verified) VALUES ('Old Try', %s, %s, 'Client', 'Active', 0)",
                  (old_mail, am.generate_password_hash('OldPass-1', method='pbkdf2:sha256')))
        c.execute("INSERT INTO Client (user_id, client_risk_level) VALUES (%s, 'Minimal')", (c.lastrowid,))
    r = login(app.test_client(), old_mail, 'OldPass-1')
    check('an old unfinished sign-up cannot sign in (403)', r.status_code == 403 and r.get_json()['unfinished_signup'], r.get_json())
    again = app.test_client()
    r = again.post('/register', json={**details, 'email': old_mail, 'name': 'New Try'})
    check('... it no longer blocks its address', r.status_code == 200, r.get_json())
    check('... it is unchanged until the last step', saved_account(old_mail)[0]['user_full_name'] == 'Old Try')
    verify(again, latest_code(old_mail), old_mail)
    r = finish(again, email=old_mail, name='New Try')
    row = saved_account(old_mail)
    check('... and finishing replaces its details', r.status_code == 200 and len(row) == 1 and row[0]['user_full_name'] == 'New Try' and row[0]['user_email_verified'] == 1
          and login(app.test_client(), old_mail, 'Password-1').status_code == 200 and login(app.test_client(), old_mail, 'OldPass-1').status_code == 401, (r.get_json(), row))

    # ================= 2. Forgot password
    other = app.test_client()
    check('signed in on a second device', login(other, email, 'Password-1').status_code == 200)
    check('login no longer issues a bearer token', 'auth_token' not in login(app.test_client(), email, 'Password-1').get_json())
    r = app.test_client().post('/api/auth/forgot_password', json={'email': f'ghost{RUN}@test.com'})
    check('forgot password: unknown email gets the same reply and no email', r.status_code == 200 and mails_to(f'ghost{RUN}@test.com') == 0)
    fp = app.test_client()
    r = fp.post('/api/auth/forgot_password', json={'email': email})
    check('forgot password sends a reset code', r.status_code == 200 and latest_code(email, 'reset') is not None, r.get_json())
    rc = latest_code(email, 'reset')
    check('reset: confirm mismatch refused', fp.post('/api/auth/reset_password', json={'email': email, 'code': rc, 'new_password': 'NewPass-123', 'confirm_password': 'NewPass-124'}).status_code == 400)
    check('reset: short password refused', fp.post('/api/auth/reset_password', json={'email': email, 'code': rc, 'new_password': 'short', 'confirm_password': 'short'}).status_code == 400)
    bad = '000000' if rc != '000000' else '111111'
    r = fp.post('/api/auth/reset_password', json={'email': email, 'code': bad, 'new_password': 'NewPass-123', 'confirm_password': 'NewPass-123'})
    check('reset: wrong code refused', r.status_code == 400 and 'attempt' in r.get_json()['message'], r.get_json())
    r = fp.post('/api/auth/reset_password', json={'email': email, 'code': rc, 'new_password': 'NewPass-123', 'confirm_password': 'NewPass-123'})
    check('reset with the right code succeeds', r.status_code == 200, r.get_json())
    check('old password no longer works', login(app.test_client(), email, 'Password-1').status_code == 401)
    check('new password works', login(app.test_client(), email, 'NewPass-123').status_code == 200)
    check('other signed-in devices are signed out', other.get('/api/profile').status_code == 401)
    check('reset code cannot be reused', fp.post('/api/auth/reset_password', json={'email': email, 'code': rc, 'new_password': 'Again-1234', 'confirm_password': 'Again-1234'}).status_code == 400)
    check('forgot password works for counselors too', app.test_client().post('/api/auth/forgot_password', json={'email': 'counselor@mindvision.com'}).status_code == 200 and latest_code('counselor@mindvision.com', 'reset'))
    with db().cursor() as c:
        c.execute("UPDATE User SET user_account_status = 'Suspended' WHERE user_email = 'client@mindvision.com'")
    before = mails_to('client@mindvision.com')
    app.test_client().post('/api/auth/forgot_password', json={'email': 'client@mindvision.com'})
    check('suspended account gets no reset email', mails_to('client@mindvision.com') == before)
    with db().cursor() as c:
        c.execute("UPDATE User SET user_account_status = 'Active' WHERE user_email = 'client@mindvision.com'")
    check('seed accounts are already verified', login(app.test_client(), 'client@mindvision.com', 'client123').status_code == 200)

    # ================= 3. Live dashboard summary (auto refresh)
    x = app.test_client()
    login(x, email, 'NewPass-123')
    s = x.get('/api/client/dashboard_summary').get_json()
    check('summary before any check-in', s['status'] == 'success' and s['checkins'] == [] and s['next_session'] is None and not s['has_counselor'], s)
    x.post(f'/api/assessments/phq9/{cid}', json={'answers': [2, 2, 1, 1, 2, 1, 1, 1, 0]})
    s = x.get('/api/client/dashboard_summary').get_json()
    check('PHQ-9 appears in the summary straight away', [c['type'] for c in s['checkins']] == ['PHQ-9'] and s['checkins'][0]['score'] == 11, s['checkins'])
    x.post(f'/api/assessments/gad7/{cid}', json={'answers': [1, 1, 1, 1, 1, 0, 0]})
    s = x.get('/api/client/dashboard_summary').get_json()
    check('GAD-7 appears in the summary straight away', [c['type'] for c in s['checkins']] == ['PHQ-9', 'GAD-7'], s['checkins'])
    page = x.get('/client_dashboard').get_data(as_text=True)
    check('dashboard page has the live refresh hooks', 'refreshDashboard()' in page and 'id="checkinValue"' in page and 'setInterval(' in page)
    check('summary is client-only', app.test_client().get('/api/client/dashboard_summary').status_code in (401, 302))

    # ================= 4. Triage history
    A = app.test_client(); login(A, 'counselor@mindvision.com', 'counselor123')
    admin = app.test_client(); login(admin, 'admin@mindvision.com', 'admin123')
    assert admin.post('/api/admin/counselors', json={'name': 'Dr. B', 'email': f'b{RUN}@test.com', 'password': 'Password-B1', 'specialization': 'CBT'}).status_code == 201
    B = app.test_client(); login(B, f'b{RUN}@test.com', 'Password-B1')

    x.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    hist = lambda cl: cl.get(f'/api/triage/history/{cid}').get_json().get('history', [])
    h = hist(A)
    check('Phase 1 opening is in the history (automated)', h and h[0]['action'] in ('Phase 1 opened', 'Phase 1 priority raised') and h[0]['actor_name'] == 'Automated screening', h[:1])
    check('A accepts', A.post(f'/api/accept_client/{cid}').status_code == 200)
    tid = [t for t in A.get('/api/triage_list').get_json()['clients'] if t['client_id'] == cid][0]['triage_id']
    A.post(f'/api/chat/{cid}', json={'message': 'Hello, I have read your journal.'})
    x.post(f'/api/chat/{cid}', json={'message': 'Thank you for writing.'})
    A.post(f'/api/triage/{tid}/validate_phase2', json={'confirmed_type': 'Suicidal risk', 'validated_priority': 'Severe', 'vital_notes': 'HR 102, poor sleep', 'clinical_notes': 'Safety plan agreed with client'})
    A.post(f'/api/triage/reclassify/{cid}', json={'risk_level': 'Moderate', 'notes': 'Improved after two sessions'})
    h = hist(A)
    actions = [e['action'] for e in h]
    check('history lists accept, validation and re-classification', {'Accepted', 'Phase 2 validated', 'Re-classified'} <= set(actions), actions)
    v = [e for e in h if e['action'] == 'Phase 2 validated'][0]
    check('validation entry: who, level, type, vitals, notes',
          v['actor_name'] == 'Dr. Smith' and v['to_level'] == 'Severe' and v['confirmed_type'] == 'Suicidal risk'
          and v['vital_notes'] == 'HR 102, poor sleep' and v['notes'] == 'Safety plan agreed with client', v)
    rc_ = [e for e in h if e['action'] == 'Re-classified'][0]
    check('re-classification entry: who, from, to, reason',
          rc_['actor_name'] == 'Dr. Smith' and rc_['from_level'] == 'Severe' and rc_['to_level'] == 'Moderate' and rc_['notes'] == 'Improved after two sessions', rc_)
    check('newest entry first', h[0]['action'] == 'Re-classified')
    with db().cursor() as c:
        c.execute("SELECT history_notes, history_vital_notes, history_confirmed_type FROM TriageHistory WHERE history_action = 'Phase 2 validated' AND client_id = %s", (cid,))
        raw = c.fetchone()
    check('history notes and confirmed type are stored encrypted', raw['history_notes'].startswith('ENC::GCM::v1::')
          and raw['history_vital_notes'].startswith('ENC::GCM::v1::') and raw['history_confirmed_type'].startswith('ENC::GCM::v1::'))
    check('other counselor cannot read the history (403)', B.get(f'/api/triage/history/{cid}').status_code == 403)
    check('client cannot read the history (403)', x.get(f'/api/triage/history/{cid}').status_code == 403)
    check('admin can read the history', len(hist(admin)) == len(h))
    page = A.get(f'/client/{cid}').get_data(as_text=True)
    check('client page shows the Triage history section', 'id="triageHistory"' in page and 'fetchTriageHistory()' in page)

    # Counselor change, then the client chooses A again through a session request
    x.post('/api/client/change_counselor', json={'reason': 'Prefer a different approach'})
    check('counselor change is in the history', hist(admin)[0]['action'] == 'Counselor changed' and 'Prefer a different approach' in hist(admin)[0]['notes'])
    day = (date.today() + timedelta(days=4)).isoformat()
    x.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '11:00'})
    aid = [a for a in A.get('/api/counselor/appointments').get_json()['appointments'] if a['client_id'] == cid and a['appoint_status'] == 'Pending Counselor'][0]['appoint_id']
    check('A accepts the session request', A.post(f'/api/counselor/appointment_response/{aid}', json={'response': 'Accept'}).status_code == 200)
    with db().cursor() as c:
        c.execute("SELECT counselor_id, triage_status FROM TriageRecord WHERE client_id = %s ORDER BY triage_id DESC LIMIT 1", (cid,))
        latest = c.fetchone()
    check('re-chosen counselor takes the open intake (not left in the shared queue)', latest['counselor_id'] == 1 and latest['triage_status'] == 'Accepted', latest)
    check('B no longer sees the client in the queue', cid not in [t['client_id'] for t in B.get('/api/triage_list').get_json()['clients']])
    check('acceptance through a session request is in the history', hist(A)[0]['action'] == 'Accepted' and 'session request' in hist(A)[0]['notes'])
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
