"""Client safety features (25 Dec 2026): contacts, helplines, alerts outside the app, session reminders, access log,
working hours and leave, safety plans.

- Phone and emergency contact are shown to the client's own counselor and administrators only.
- A Moderate or Severe case also emails the counselors; a failed email is tried again; a Severe case nobody picks up is
  alerted again, to the administrators too. Emails carry the level only.
- An agreed session is reminded once about a day and once within the hour before it, again after it is moved.
- Every opening of a record by a counselor or administrator is logged once per visit; only administrators read the log.
- Clients can only book within a counselor's saved hours and not during leave; cases do not wait for someone on leave.
- Only the assigned counselor writes a safety plan; it is stored encrypted and every version is kept.
- Their pages: "Get help now" for clients, "Record access" for administrators, "Hours and leave" for counselors, and the
  safety plan on the client record and on the client's own page.
Run: cd webapp && venv/Scripts/python.exe tests/test_safety_features.py
"""
import os
import sys
from datetime import date, datetime, timedelta
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_safety_test'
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
VALID = {'confirmed_type': 'Depression', 'validated_priority': 'Moderate', 'vital_notes': 'Tired',
         'clinical_notes': 'Safety plan agreed'}


def check(name, cond, detail=''):
    results.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))


def sql(query, args=()):
    with pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, autocommit=True,
                         cursorclass=pymysql.cursors.DictCursor) as d, d.cursor() as c:
        c.execute(query, args)
        return c.fetchall()


def one(query, args=()):
    row = sql(query, args)
    return list(row[0].values())[0] if row else None


def weekday_ahead(weekday):
    """The next date with this weekday (Monday = 0) that is at least a week away."""
    day = date.today() + timedelta(days=7)
    return day + timedelta(days=(weekday - day.weekday()) % 7)


try:
    import init_db
    init_db.init_db()
    from app import app
    from backend import alert_service, mail_service

    sent, broken = [], [False]

    def fake_send(to, subject, body):
        if broken[0]:
            raise mail_service.MailError('connection refused')
        sent.append((to, subject, body))
    mail_service.send_email = fake_send

    def login(email, pw='password123'):
        cl = app.test_client()
        assert cl.post('/login', json={'email': email, 'password': pw}).status_code == 200, email
        return cl

    admin = login('admin@mindvision.com', 'admin123')
    A = login('counselor@mindvision.com', 'counselor123')
    admin.post('/api/admin/counselors', json={'name': 'Dr. B', 'email': 'b@test.com', 'password': 'password123',
                                              'specialization': 'CBT, anxiety', 'years_experience': 5})
    B = login('b@test.com')
    b = sql("SELECT c.counselor_id, c.user_id FROM Counselor c JOIN User u ON u.user_id = c.user_id WHERE u.user_email = 'b@test.com'")[0]
    B_ID, B_UID = b['counselor_id'], b['user_id']
    A_UID = one("SELECT user_id FROM Counselor WHERE counselor_id = 1")
    ADMIN_UID = one("SELECT user_id FROM User WHERE user_role = 'Admin'")
    # The seeded case and session would add their own alerts and reminders
    sql("UPDATE TriageRecord SET triage_status = 'Archived'")
    sql("DELETE FROM Notification")
    sql("DELETE FROM Appointment")

    def register(name, email, **extra):
        cl = app.test_client()
        d = cl.post('/register', json={'name': name, 'email': email, 'password': 'password123', **extra}).get_json()
        return cl, d['client_id'], d['user_id']

    def mails(uid=None, status=None):
        return sql('SELECT * FROM EmailOutbox WHERE (%s IS NULL OR user_id = %s) AND (%s IS NULL OR mail_status = %s) ORDER BY mail_id',
                   (uid, uid, status, status))

    def titles(uid):
        return [n['notification_title'] for n in sql('SELECT notification_title FROM Notification WHERE user_id = %s ORDER BY notification_id', (uid,))]

    def wait(triage_id, **ago):
        """Pretends the case has waited this long, and the emails already written were written then."""
        sql('UPDATE TriageHistory SET history_created_at = %s WHERE triage_id = %s', (datetime.now() - timedelta(**ago), triage_id))

    # ---- Alerts by email
    X, xid, xuid = register('Aminah Binti Test', 'x@test.com', phone_number='+60 12-555 0199', emergency_contact='Farid (brother), +60 12-555 0188')
    X.post(f'/api/assessments/phq9/{xid}', json={'answers': [2, 2, 2, 2, 2, 0, 0, 0, 0]})   # 10: Moderate
    tid = one("SELECT triage_id FROM TriageRecord WHERE client_id = %s", (xid,))
    check('a Moderate case writes one email to each available counselor', [m['user_id'] for m in mails()] == [A_UID, B_UID], mails())
    text = ' '.join(m['mail_subject'] + m['mail_body'] for m in mails())
    check('... with the level and no name, type or score', 'Moderate' in text and not any(
        w in text for w in ('Aminah', 'PHQ', 'epress', 'score', 'x@test.com')), text)
    os.environ['MAIL_APP_URL'] = 'https://mindvision.example/'
    done = alert_service.run_once()
    del os.environ['MAIL_APP_URL']
    check('the worker sends them once', done['emails']['Sent'] == 2 and len(sent) == 2 and {m['mail_status'] for m in mails()} == {'Sent'}, done)
    check('... to the address of the account', {t[0] for t in sent} == {'counselor@mindvision.com', 'b@test.com'}, sent)
    check('... and say where to sign in when the address is set', all(
        'Sign in to MindVision at https://mindvision.example to see' in t[2] for t in sent), sent)
    check('... and a second round sends nothing', alert_service.run_once()['emails']['Sent'] == 0 and len(sent) == 2)
    X.post(f'/api/assessments/gad7/{xid}', json={'answers': [2, 2, 2, 2, 2, 0, 0]})
    check('another result in the same hour: a notification, no second email',
          len(mails()) == 2 and sum('PHQ-9' in t or 'GAD-7' in t or 'Moderate' in t for t in titles(A_UID)) >= 1
          and one('SELECT COUNT(*) FROM Notification WHERE user_id = %s', (A_UID,)) == 2, titles(A_UID))
    check('a Moderate case is not alerted again', (wait(tid, hours=7), alert_service.run_once())[1]['waiting'] == 0)

    # ---- Failed, expired and inactive
    broken[0] = True
    X.post(f'/api/assessments/{xid}', json={'journal': CRISIS})
    severe = mails(status='Pending')
    check('a higher level is emailed even in the same hour', len(severe) == 2 and 'Severe' in severe[0]['mail_subject'], severe)
    now = datetime.now()
    alert_service.run_once(now)
    m = mails(status='Pending')
    check('an email the server refuses stays waiting with the error', len(m) == 2 and m[0]['mail_attempts'] == 1
          and m[0]['mail_error'] == 'connection refused' and m[0]['mail_next_try_at'] > now, m)
    check('... and is not tried again before its time', alert_service.run_once(now)['emails'] == {'Sent': 0, 'Skipped': 0, 'Failed': 0, 'Pending': 0})
    logs = admin.get('/api/admin/logs').get_json()['logs']
    check("the admin's log says so", any('2 sent, 2 waiting, 0 given up' in x['message'] and 'connection refused' in x['message'] for x in logs),
          [x['message'] for x in logs][:4])
    sql("UPDATE EmailOutbox SET mail_expires_at = %s WHERE mail_id = %s", (now, m[0]['mail_id']))
    for minutes in alert_service.MAIL_RETRY_MINUTES:
        sql('UPDATE EmailOutbox SET mail_next_try_at = %s WHERE mail_status = %s', (now, 'Pending'))
        alert_service.run_once(now + timedelta(seconds=1))
    check('an email past its time is skipped, one that keeps failing is given up',
          [x['mail_status'] for x in mails() if x['mail_id'] in (m[0]['mail_id'], m[1]['mail_id'])] == ['Skipped', 'Failed'], mails())
    broken[0] = False

    # ---- A Severe case nobody accepts
    sent.clear()
    sql('DELETE FROM Notification')
    check('the case is now Severe and in the shared queue', sql('SELECT triage_priority p, counselor_id c FROM TriageRecord WHERE triage_id = %s', (tid,))[0] == {'p': 'Severe', 'c': None})
    wait(tid, minutes=20)
    check('no second alert after 20 minutes', alert_service.run_once()['waiting'] == 0)
    wait(tid, minutes=35)
    done = alert_service.run_once()
    check('after 30 minutes both counselors and the administrator are alerted', done['waiting'] == 3
          and all('Severe case still waiting' in titles(u) for u in (A_UID, B_UID, ADMIN_UID)), done)
    check('... by email too, without the client', len(sent) == 3 and not any('Aminah' in s + body for _, s, body in sent), sent)
    check('... once', alert_service.run_once()['waiting'] == 0)
    wait(tid, hours=2, minutes=5)
    check('again after 2 hours', alert_service.run_once()['waiting'] == 3)
    wait(tid, days=3, hours=1)
    check('a long wait gives one alert, not all the missed ones', alert_service.run_once()['waiting'] == 3)
    check('... which says how long', any('3 days' in s for _, s, _ in sent), sent)
    check('B accepts the case', B.post(f'/api/accept_client/{xid}').status_code == 200)
    wait(tid, days=4, hours=1)
    check('an accepted case is not alerted again', alert_service.run_once()['waiting'] == 0)

    # ---- Phone and emergency contact
    Y, yid, yuid = register('Client Y', 'y@test.com', phone_number='+60 13-555 0111', emergency_contact='Mei, +60 13-555 0122')
    Y.post(f'/api/assessments/{yid}', json={'journal': CRISIS})
    page = A.get(f'/client/{yid}').get_data(as_text=True)
    check('an intake that is not accepted yet hides phone and emergency contact',
          '555 0111' not in page and '555 0122' not in page and 'after you accept the case' in page)
    page = B.get(f'/client/{xid}').get_data(as_text=True)
    check("the client's own counselor sees both", 'tel:+60125550199' in page and 'Farid (brother), +60 12-555 0188' in page)
    check('... and so does an administrator', '+60 13-555 0111' in admin.get(f'/client/{yid}').get_data(as_text=True))
    Z, zid, zuid = register('Client Z', 'z@test.com')
    page = admin.get(f'/client/{zid}').get_data(as_text=True)
    check('missing contacts are said to be missing', 'No phone number given' in page and 'Emergency contact: none given' in ' '.join(page.split()))
    ctx = {}
    with app.test_request_context():
        app.update_template_context(ctx)
    check('every page can show the helplines', [c['number'] for c in ctx['helplines']['contacts']] == ['999', '03-7627 2929', '15555'])

    def text(cl, url):
        r = cl.get(url)
        assert r.status_code == 200, (url, r.status_code)
        return r.get_data(as_text=True)
    calls = ['href="tel:999"', 'href="tel:03-76272929"', 'href="tel:15555"']
    pages = ['/client_dashboard', '/my_chat', '/my_journal', '/my_progress', '/my_safety_plan', '/library', '/profile', f'/video_consult/{xid}']
    missing = [p for p in pages if not all(t in text(X, p) for t in calls + ['id="helpModal"', 'help-btn', 'help-top'])]
    check('every client page has "Get help now" with the three numbers to call', not missing, missing)
    check('... pages of counselors and administrators do not', not any(
        'id="helpModal"' in text(cl, p) for cl, p in ((B, '/counselor_dashboard'), (B, f'/client/{xid}'), (admin, '/admin_dashboard'))))
    page = text(app.test_client(), '/login')
    check('the sign-in page has the two numbers that answer at any hour', 'Need help now?' in page and calls[0] in page and calls[1] in page)

    # ---- Who opened a record
    def visits(cid):
        return [(v['user_id'], v['access_basis']) for v in sql('SELECT user_id, access_basis FROM RecordAccessLog WHERE client_id = %s ORDER BY access_id', (cid,))]
    check('each visit so far is logged with its reason',
          visits(yid) == [(A_UID, 'Reviewing an intake or request'), (ADMIN_UID, 'Administrator')]
          and visits(xid) == [(B_UID, 'Assigned counselor')], (visits(yid), visits(xid)))
    for url in (f'/client/{xid}', f'/api/journals/{xid}', f'/api/triage/history/{xid}', f'/api/progress/{xid}', f'/api/chat/{xid}', f'/api/safety_plan/{xid}'):
        assert B.get(url).status_code == 200, url
    check('the page and all its lists are one visit', visits(xid) == [(B_UID, 'Assigned counselor')], visits(xid))
    sql('UPDATE RecordAccessLog SET access_first_at = access_first_at - INTERVAL 31 MINUTE, access_last_at = access_last_at - INTERVAL 31 MINUTE')
    B.get(f'/api/progress/{xid}')
    check('opening it again later is a new visit, also without the page', len(visits(xid)) == 2, visits(xid))
    X.get(f'/api/progress/{xid}')
    X.get(f'/api/safety_plan/{xid}')
    A.get(f'/client/{xid}')
    A.get(f'/api/journals/{xid}')
    check("the client's own reading and a refused request are not logged", len(visits(xid)) == 2, visits(xid))
    log = admin.get(f'/api/admin/access_log?client_id={xid}').get_json()['visits']
    check('the administrator reads the log', len(log) == 2 and log[0]['viewer_name'] == 'Dr. B' and log[0]['client_name'] == 'Aminah Binti Test', log)
    check('... for all clients too', {v['client_id'] for v in admin.get('/api/admin/access_log').get_json()['visits']} == {xid, yid, zid})
    check('counselors and clients cannot', B.get('/api/admin/access_log').status_code in (302, 403) and X.get('/api/admin/access_log').status_code in (302, 403))
    check('the page is in the administrator menu only', 'href="/admin/record_access"' in text(admin, '/admin_dashboard')
          and 'id="visitRows"' in text(admin, '/admin/record_access') and 'href="/admin/record_access"' not in text(B, '/counselor_dashboard')
          and B.get('/admin/record_access').status_code in (302, 403) and X.get('/admin/record_access').status_code in (302, 403))
    log = admin.get(f'/api/admin/access_log?user_id={ADMIN_UID}').get_json()
    check('the list can be narrowed to the person who opened the record', {(v['viewer_role'], v['user_id']) for v in log['visits']} == {('Admin', ADMIN_UID)}
          and {v['client_id'] for v in log['visits']} == {yid, zid}, log['visits'])
    check('... and the filters still offer everyone in the log', {c['id'] for c in log['clients']} == {xid, yid, zid}
          and {v['id'] for v in log['viewers']} == {A_UID, B_UID, ADMIN_UID}, log)
    for _ in range(130):
        sql("INSERT INTO RecordAccessLog (client_id, user_id, access_basis) VALUES (%s, %s, 'Assigned counselor')", (xid, B_UID))
    first = admin.get('/api/admin/access_log').get_json()
    rest = admin.get(f"/api/admin/access_log?before={first['visits'][-1]['access_id']}").get_json()
    ids = [v['access_id'] for v in first['visits'] + rest['visits']]
    check('a long list comes 100 visits at a time, newest first and without gaps', len(first['visits']) == 100 and first['more'] and not rest['more']
          and ids == [r['access_id'] for r in sql('SELECT access_id FROM RecordAccessLog ORDER BY access_id DESC')], (len(first['visits']), len(rest['visits'])))
    check('nobody can change or delete it', {admin.open('/api/admin/access_log', method=m).status_code for m in ('POST', 'PUT', 'DELETE')} == {405})

    # ---- Session reminders
    def session_at(cid, couns, when, status='Scheduled', kind='Video call'):
        sql("INSERT INTO Appointment (client_id, counselor_id, appoint_date, appoint_start_time, appoint_type, appoint_status) VALUES (%s, %s, %s, %s, %s, %s)",
            (cid, couns, when.date(), when.time().replace(microsecond=0), kind, status))
        return one('SELECT MAX(appoint_id) FROM Appointment')
    sql('DELETE FROM EmailOutbox')
    sql('DELETE FROM Notification')
    sql("UPDATE TriageRecord SET triage_status = 'Archived' WHERE client_id = %s", (yid,))   # it would be alerted again below
    sent.clear()
    now = datetime.now().replace(second=0, microsecond=0)
    s1 = session_at(xid, B_ID, now + timedelta(hours=30))
    session_at(zid, B_ID, now + timedelta(hours=20), status='Pending Counselor')
    check('no reminder 30 hours before, or for a request nobody agreed to', alert_service.run_once(now)['reminders'] == 0)
    day_before = now + timedelta(hours=7)
    check('a day before, client and counselor are reminded', alert_service.run_once(day_before)['reminders'] == 2
          and 'Session reminder' in titles(xuid) and 'Session reminder' in titles(B_UID))
    check('... once, by email too', alert_service.run_once(day_before + timedelta(minutes=5))['reminders'] == 0
          and {t for t, _, _ in sent} == {'x@test.com', 'b@test.com'}, sent)
    check("... and the counselor's email does not name the client", not any('Aminah' in body for to, _, body in sent if to == 'b@test.com')
          and all('by video call' in body for _, _, body in sent), sent)
    hour_before = now + timedelta(hours=29, minutes=20)
    check('and again within the hour before', alert_service.run_once(hour_before)['reminders'] == 2)
    check('not after it has started', alert_service.run_once(now + timedelta(hours=30, minutes=1))['reminders'] == 0)
    sql('UPDATE Appointment SET appoint_date = %s, appoint_start_time = %s WHERE appoint_id = %s',
        ((now + timedelta(hours=40)).date(), (now + timedelta(hours=40)).time(), s1))
    check('a moved session is reminded again for its new time', alert_service.run_once(now + timedelta(hours=20))['reminders'] == 2)
    check('the reminder is linked to its session', one("SELECT COUNT(*) FROM Notification WHERE notification_type = 'Reminder' AND appointment_id = %s", (s1,)) == 6)
    sql('DELETE FROM Notification')
    sql('DELETE FROM Appointment')

    # ---- Working hours
    mon, tue, sun = weekday_ahead(0), weekday_ahead(1), weekday_ahead(6)

    def busy(day, couns=B_ID, cl=None):
        return (cl or X).get(f'/api/counselor/{couns}/busy?date={day}').get_json()

    def ask(cl, day, time, couns=B_ID):
        return cl.post('/api/matching/request', json={'counselor_id': couns, 'date': str(day), 'time': time})
    d = busy(sun)
    check('without saved hours every day has the 18 start times from 09:00', len(d['slots']) == 18 and d['slots'][0]['time'] == '09:00'
          and d['slots'][-1]['time'] == '17:30' and d['closed'] is None and d['hours'] is None, d)
    check('... and a client may still ask for another time', ask(X, mon, '19:00').status_code == 200)
    ask(Z, tue, '11:00')
    week = [{'weekday': 0, 'start': '10:00', 'end': '16:00'}, {'weekday': 1, 'start': '10:00', 'end': '16:00'}]
    r = B.post('/api/counselor/hours', json={'hours': week})
    check('saving hours lists only the sessions that no longer fit', r.status_code == 200
          and [(s['client_name'], s['time']) for s in r.get_json()['sessions']] == [('Aminah Binti Test', '19:00')], r.get_json())
    d = busy(mon)
    check('a working day offers the times that fit in it', [s['time'] for s in d['slots']][0] == '10:00' and d['slots'][-1]['time'] == '15:00'
          and d['hours'] == {'start': '10:00', 'end': '16:00'}, d)
    d = busy(sun)
    check('another day is closed', d['closed'] == 'off' and d['slots'] == [], d)
    r = ask(X, sun, '10:00')
    check('... and refused with the reason', r.status_code == 409 and 'does not work on Sundays' in r.get_json()['error'], r.get_json())
    r = ask(X, mon, '15:30')
    check('a session that would end after hours is refused', r.status_code == 409 and '10:00 to 16:00' in r.get_json()['error'], r.get_json())
    check('one within hours is accepted', ask(X, mon, '15:00').status_code == 200)
    sid = one('SELECT MAX(appoint_id) FROM Appointment')
    check('a client cannot move a session outside the hours', X.post(f'/api/appointment/{sid}/reschedule', json={'date': str(sun), 'time': '10:00'}).status_code == 409)
    check('the counselor can offer any time', B.post(f'/api/appointment/{sid}/reschedule', json={'date': str(sun), 'time': '20:00'}).status_code == 200)
    check('the other counselor is not affected', len(busy(sun, couns=1)['slots']) == 18)
    check('the counselor reads their own week', [(h['day'], h['start']) for h in B.get('/api/counselor/schedule').get_json()['hours']] == [('Monday', '10:00'), ('Tuesday', '10:00')])
    bad = {'no days': [], 'not a list': 'Mon', 'day twice': [week[0], week[0]], 'unknown day': [{'weekday': 7, 'start': '10:00', 'end': '16:00'}],
           'shorter than a session': [{'weekday': 0, 'start': '10:00', 'end': '10:30'}], 'end before start': [{'weekday': 0, 'start': '16:00', 'end': '10:00'}],
           'not a time': [{'weekday': 0, 'start': 'ten', 'end': '16:00'}], 'number as time': [{'weekday': 0, 'start': 10, 'end': 16}], 'true as day': [{'weekday': True, 'start': '10:00', 'end': '16:00'}]}
    wrong = [k for k, v in bad.items() if B.post('/api/counselor/hours', json={'hours': v}).status_code != 400]
    check('hours that make no sense are refused and change nothing', not wrong and len(B.get('/api/counselor/schedule').get_json()['hours']) == 2, wrong)
    check('only counselors have a schedule', X.post('/api/counselor/hours', json={'hours': week}).status_code in (302, 403)
          and admin.get('/api/counselor/schedule').status_code in (302, 403))

    # ---- Leave
    first, last = tue, tue + timedelta(days=3)
    r = B.post('/api/counselor/leave', json={'start_date': str(first), 'end_date': str(last), 'note': 'Family matters'})
    check('adding leave lists the sessions in it', r.status_code == 200 and [s['client_name'] for s in r.get_json()['sessions']] == ['Client Z'], r.get_json())
    d = B.get('/api/counselor/schedule').get_json()
    check('the schedule keeps listing them until they are moved', [(s['client_name'], s['date']) for s in d['sessions']] == [('Client Z', str(tue))], d['sessions'])
    page = text(B, '/counselor_dashboard')
    check('the counselor sets both on the dashboard', all(t in page for t in ('id="hoursModal"', 'id="hoursForm"', 'id="leaveForm"', 'Hours and leave')))
    d = busy(tue)
    check('clients see until when, never the note', d['closed'] == 'leave' and d['away_until'] == str(last) and d['slots'] == []
          and 'Family' not in str(d), d)
    check("a leave that has not started is not on the client's card", X.get('/api/client/dashboard_summary').get_json()['counselor_away_until'] is None)
    r = ask(X, tue, '10:00')
    check('booking in the leave is refused with the date', r.status_code == 409 and f'{last:%d %b %Y}' in r.get_json()['error'], r.get_json())
    check('the day before is still open', busy(mon)['closed'] is None)
    dup = B.post('/api/counselor/leave', json={'start_date': str(last), 'end_date': str(last + timedelta(days=2))})
    check('leave that overlaps is refused', dup.status_code == 409, dup.get_json())
    wrong = [k for k, v in {'past': (date.today() - timedelta(days=1), last), 'reversed': (last, first), 'empty': ('', ''),
                            'too long': (first, first + timedelta(days=400))}.items()
             if B.post('/api/counselor/leave', json={'start_date': str(v[0]), 'end_date': str(v[1])}).status_code != 400]
    check('dates that make no sense are refused', not wrong, wrong)
    leave_id = B.get('/api/counselor/schedule').get_json()['leave'][0]['leave_id']
    sql('UPDATE CounselorLeave SET leave_start_date = CURDATE() WHERE leave_id = %s', (leave_id,))
    until, page = f'{last.day} {last:%b %Y}', text(X, '/client_dashboard')
    check("during the leave the client's card says until when, without the note", f'Away until {until}' in page and 'Family' not in page
          and X.get('/api/client/dashboard_summary').get_json()['counselor_away_until'] == until, until)
    check('another counselor cannot remove it', A.post(f'/api/counselor/leave/{leave_id}/delete').status_code == 404)
    check('the counselor can, and the days are open again', B.post(f'/api/counselor/leave/{leave_id}/delete').status_code == 200 and busy(tue)['closed'] is None)

    # ---- Cases while a counselor is away
    X.post(f'/api/chat/{xid}', json={'message': 'Hello'})
    B.post(f'/api/chat/{xid}', json={'message': 'Hi, how are you?'})
    check('B validates the case of X', B.post(f'/api/triage/{tid}/validate_phase2', json=VALID).status_code == 200)
    sql('DELETE FROM Notification')
    sql('DELETE FROM Appointment')
    X.post(f'/api/assessments/{xid}', json={'journal': CRISIS})
    own = sql('SELECT triage_id, counselor_id FROM TriageRecord WHERE client_id = %s ORDER BY triage_id DESC LIMIT 1', (xid,))[0]
    check('a new result goes to their own counselor', own['counselor_id'] == B_ID and own['triage_id'] != tid, own)
    sql('DELETE FROM Notification')
    sql('UPDATE Chat SET chat_sent_at = chat_sent_at - INTERVAL 1 DAY')   # the chat was before this case, not an answer to it
    wait(own['triage_id'], minutes=40)
    done = alert_service.run_once()
    check('a Severe case waiting for its own counselor alerts them and the administrator', done['waiting'] == 2
          and 'Severe case still waiting' in titles(B_UID) and 'Severe case still waiting' in titles(ADMIN_UID) and not titles(A_UID), done)
    B.post(f'/api/progress/{xid}', json={'goal': 'Safety', 'milestone': '', 'notes': 'Called the client, safe tonight'})
    wait(own['triage_id'], hours=2, minutes=5)
    check('a progress note about the client ends the alerts', alert_service.run_once()['waiting'] == 0)
    today = str(date.today())
    B.post('/api/counselor/leave', json={'start_date': today, 'end_date': today})
    check('a case the counselor has answered stays with them during leave', alert_service.run_once()['released'] == 0)
    sql('DELETE FROM ClinicalProgress')
    sql('DELETE FROM Notification')
    done = alert_service.run_once()
    moved = sql('SELECT counselor_id, triage_status, triage_priority FROM TriageRecord WHERE triage_id = %s', (own['triage_id'],))[0]
    check('one they have not answered goes to the shared queue', done['released'] == 1 and moved['counselor_id'] is None and moved['triage_priority'] == 'Severe', (done, moved))
    check('... which alerts the other counselor, not the one on leave', 'Case waiting in the intake queue' in titles(A_UID) and not titles(B_UID), (titles(A_UID), titles(B_UID)))
    check('... and is in the history', 'is on leave until' in A.get(f'/api/triage/history/{xid}').get_data(as_text=True))
    check('A accepts it', A.post(f'/api/accept_client/{xid}').status_code == 200)

    W, wid, wuid = register('Client W', 'w@test.com')
    W.post(f'/api/assessments/{wid}', json={'journal': CRISIS})
    A.post(f'/api/accept_client/{wid}')
    sql("UPDATE TriageRecord SET triage_status = 'Validated', triage_phase = 'Phase 2: Post-Vital' WHERE client_id = %s", (wid,))
    A.post('/api/counselor/leave', json={'start_date': today, 'end_date': today})
    sql('DELETE FROM Notification')
    sql('DELETE FROM EmailOutbox')
    r = W.post(f'/api/assessments/{wid}', json={'journal': CRISIS})
    new = sql('SELECT triage_id, counselor_id FROM TriageRecord WHERE client_id = %s ORDER BY triage_id DESC LIMIT 1', (wid,))[0]
    check('a new result while their counselor is away goes to the shared queue', new['counselor_id'] is None, new)
    check('... and with every counselor away the administrator is told, by email too',
          any('No counselor available' in t for t in titles(ADMIN_UID)) and [m['user_id'] for m in mails()] == [ADMIN_UID] and not titles(A_UID), (titles(ADMIN_UID), mails()))
    check('the client is not told that a counselor was notified', r.get_json()['counselor_notified'] is False and r.get_json()['crisis_support'])
    sql('DELETE FROM CounselorLeave')
    check('after the leave the case is offered to counselors again', (wait(new['triage_id'], minutes=40), alert_service.run_once())[1]['waiting'] >= 3)

    # ---- Safety plan
    plan = {'warning_signs': 'I stop answering messages', 'own_coping': 'Walk by the sea', 'support_people': 'Farid', 'professionals': 'Befrienders 03-7627 2929'}
    url = f'/api/safety_plan/{xid}'
    sql("UPDATE TriageRecord SET triage_status = 'Archived' WHERE triage_id = %s", (tid,))   # B's earlier case with this client
    check('a client without a plan has none', X.get(url).get_json()['plan'] is None and len(X.get(url).get_json()['parts']) == 6)
    check('only the assigned counselor can write it', B.post(url, json=plan).status_code == 403 and X.post(url, json=plan).status_code == 403
          and admin.post(url, json=plan).status_code == 403 and Z.get(url).status_code == 403)
    def queue(cl):
        return next(c for c in cl.get('/api/triage_list').get_json()['clients'] if c['client_id'] == xid)
    menu = 'href="/my_safety_plan"'
    check('a client without one finds nothing new in the menu', menu not in text(X, '/client_dashboard')
          and 'You do not have a safety plan yet' in text(X, '/my_safety_plan'))
    case = queue(A)
    check('the triage queue knows that this Severe case has none', case['client_risk_level'] == 'Severe' and case['owns_case'] and not case['has_safety_plan']
          and not queue(admin)['has_safety_plan'], case)
    page = text(A, f'/client/{xid}')
    check('the counselor writes it on the client record, an administrator only reads it', 'id="safetyPlan"' in page and 'id="planForm"' in page
          and 'id="safetyPlan"' in text(admin, f'/client/{xid}') and 'id="planForm"' not in text(admin, f'/client/{xid}'))
    check('someone reading an intake does not see the card', 'id="safetyPlan"' not in text(B, f'/client/{wid}'))   # W's new case is in the shared queue
    check('an empty plan is refused', A.post(url, json={'warning_signs': '  '}).status_code == 400)
    check('a part that is too long or not text is refused', A.post(url, json={'own_coping': 'a' * 2001}).status_code == 400 and A.post(url, json={'own_coping': 5}).status_code == 400)
    r = A.post(url, json=plan)
    check('the counselor saves it and is told what is still empty', r.status_code == 200 and len(r.get_json()['empty_parts']) == 2, r.get_json())
    raw = one('SELECT plan_content FROM SafetyPlan')
    check('it is stored encrypted', raw.startswith('ENC::GCM::v1::') and 'sea' not in raw)
    got = X.get(url).get_json()['plan']
    check('the client reads it', got['parts']['own_coping'] == 'Walk by the sea' and got['parts']['distractions'] == '' and got['readable'] and got['version'] == 1, got)
    check('... and is told, without its content', 'Your safety plan was saved' in titles(xuid) and 'sea' not in str(sql('SELECT notification_message FROM Notification WHERE user_id = %s', (xuid,))))
    page = text(X, '/my_safety_plan')
    order = [page.find(t) for t in ('Signs that a crisis may be starting', 'Walk by the sea', 'People I can ask for help', 'Befrienders 03-7627 2929')]
    check('their own page shows the filled parts in order', order == sorted(order) and order[0] > 0 and 'People and places' not in page
          and 'Written with Dr. Smith' in page and 'version 1' in page and 'window.print()' in page, order)
    check('... and is in the menu now', menu in text(X, '/client_dashboard') and menu not in text(Z, '/client_dashboard')
          and 'sea' not in text(Z, '/my_safety_plan').split('<main')[1].split('</main>')[0] and A.get('/my_safety_plan').status_code in (302, 403))
    check('the reminder in the queue is gone', bool(queue(A)['has_safety_plan']) and bool(queue(admin)['has_safety_plan']))
    A.post(url, json={**plan, 'own_coping': 'Call Farid, then walk <b>slowly</b>'})
    check('what was typed is shown as text, not as HTML', 'walk &lt;b&gt;slowly&lt;/b&gt;' in text(X, '/my_safety_plan'))
    check('a change is a new version and the old one is kept', X.get(url).get_json()['plan']['version'] == 2 and one('SELECT COUNT(*) FROM SafetyPlan') == 2)
    check('both saves are in the triage history', A.get(f'/api/triage/history/{xid}').get_data(as_text=True).count('Safety plan saved') == 2)
    sql("UPDATE SafetyPlan SET plan_content = 'ENC::GCM::v1::broken'")
    check('a plan that cannot be decrypted is reported as unreadable, not as an error', X.get(url).get_json()['plan']['readable'] is False
          and 'can no longer be read' in text(X, '/my_safety_plan'))

    # ---- One worker per database
    held = pymysql.connect(host='localhost', user='root', password='', database=TEST_DB)
    with held.cursor() as c:
        c.execute("SELECT GET_LOCK(CONCAT('mindvision-alerts-', DATABASE()), 0)")
        check('a second server process leaves the work to the first', alert_service.run_once() is None)
    held.close()
    check('... and takes over when it is gone', alert_service.run_once() is not None)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if results and all(results) else 1)
