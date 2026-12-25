"""Fixes from the report-against-system consistency check (25 Dec 2026).

- A suspended or deactivated counselor leaves no client waiting: Phase 1 cases go back to the shared queue, sessions
  that have not started are cancelled, and new results are never routed (or announced) to an inactive account.
- Rescheduling: refused for a started session, the same time, and inactive accounts; the busy route does not count
  the session being moved. Cancelling is refused once a session is declined, expired or missed.
- Phase 2 needs a rationale and an explicit level; re-classification needs an explicit level and a reason.
- Triage notes changes are kept in the triage history; the client record shows the open case, as the queue does.
- Clients get no triage level from PHQ-9, GAD-7, the library or "Find a specialist".
- Audit entries cannot be edited or deleted as incidents; the server features the report names have a button.
Run: cd webapp && venv/Scripts/python.exe tests/test_consistency_fixes.py
"""
import os
import sys
from datetime import date, datetime, timedelta
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_consistency_test'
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


def _day(n):
    return (date.today() + timedelta(days=n)).isoformat()


try:
    import init_db
    init_db.init_db()
    from app import app

    def login(email, pw='password123'):
        cl = app.test_client()
        assert cl.post('/login', json={'email': email, 'password': pw}).status_code == 200, email
        return cl

    admin = login('admin@mindvision.com', 'admin123')
    A = login('counselor@mindvision.com', 'counselor123')
    r = admin.post('/api/admin/counselors', json={'name': 'Dr. B', 'email': 'b@test.com', 'password': 'password123',
                                                  'specialization': 'CBT, anxiety', 'years_experience': 5})
    B = login('b@test.com')
    b = sql("SELECT c.counselor_id, c.user_id FROM Counselor c JOIN User u ON u.user_id = c.user_id WHERE u.user_email = 'b@test.com'")[0]
    B_ID, B_UID = b['counselor_id'], b['user_id']
    A_UID = sql("SELECT user_id FROM Counselor WHERE counselor_id = 1")[0]['user_id']

    def register(name, email):
        cl = app.test_client()
        d = cl.post('/register', json={'name': name, 'email': email, 'password': 'password123'}).get_json()
        return cl, d['client_id'], d['user_id']

    def rows(cl):
        return {x['client_id']: x for x in cl.get('/api/triage_list').get_json()['clients']}

    def notes_for(uid):
        return [n['notification_title'] for n in sql('SELECT notification_title FROM Notification WHERE user_id = %s', (uid,))]

    # ---- What the client is sent about their own level
    X, cid, xuid = register('Client X', 'x@test.com')
    levels = {'risk_level', 'risk_score', 'overall_risk_level', 'client_risk'}
    phq = X.post(f'/api/assessments/phq9/{cid}', json={'answers': [2] * 8 + [1]})
    check('PHQ-9 response has no triage level or risk score', phq.status_code == 200 and not levels & set(phq.get_json()), phq.get_json())
    check('... but still the score, the band and the crisis contacts',
          phq.get_json()['total_score'] == 17 and phq.get_json()['symptom_level'] and phq.get_json()['crisis_support'])
    gad = X.post(f'/api/assessments/gad7/{cid}', json={'answers': [2] * 7})
    check('GAD-7 response has no triage level or risk score', gad.status_code == 200 and not levels & set(gad.get_json()), gad.get_json())
    check('library recommendations do not name the level', not levels & set(X.get('/api/library/recommended').get_json()))
    check('"Find a specialist" does not name the level', not levels & set(X.get(f'/api/matching/recommend/{cid}').get_json()))

    # ---- Phase 2 and re-classification need explicit answers
    check('a triage alert reaches both active counselors', any('Triage' in t for t in notes_for(A_UID)) and any('Triage' in t for t in notes_for(B_UID)))
    check('B accepts the intake', B.post(f'/api/accept_client/{cid}').status_code == 200)
    msg = sql("SELECT notification_message FROM Notification WHERE user_id = %s AND notification_title = 'Counselor Assigned'", (xuid,))
    check('the client is told which counselor accepted', msg and 'Dr. B' in msg[0]['notification_message'], msg)
    tid = rows(B)[cid]['triage_id']
    X.post(f'/api/chat/{cid}', json={'message': 'Hello'})
    B.post(f'/api/chat/{cid}', json={'message': 'Hi, how are you?'})
    url = f'/api/triage/{tid}/validate_phase2'
    check('Phase 2 without a level is refused', B.post(url, json={k: v for k, v in VALID.items() if k != 'validated_priority'}).status_code == 400)
    check('Phase 2 without a rationale is refused', B.post(url, json={**VALID, 'clinical_notes': '  '}).status_code == 400)

    # ---- Triage notes keep a history
    before = B.get(f'/api/triage/history/{cid}').get_data(as_text=True)
    B.post(f'/api/triage/{tid}/notes', json={'notes': 'Sleeps three hours a night'})
    B.post(f'/api/triage/{tid}/notes', json={'notes': 'Sleeps three hours a night'})
    hist = sql("SELECT history_notes, history_actor_id FROM TriageHistory WHERE triage_id = %s AND history_action = 'Notes updated'", (tid,))
    check('changed triage notes are one history entry with its author, encrypted',
          len(hist) == 1 and hist[0]['history_actor_id'] == B_UID and 'Sleeps' not in hist[0]['history_notes'], hist)
    check('... and shown in the timeline', 'Sleeps three hours a night' in B.get(f'/api/triage/history/{cid}').get_data(as_text=True)
          and 'Sleeps three hours a night' not in before)
    check('saving notes does not close Phase 2 again', rows(B)[cid]['can_validate'] is True)

    check('Phase 2 with everything is accepted', B.post(url, json=VALID).status_code == 200)
    check('re-classify without a level is refused', B.post(f'/api/triage/reclassify/{cid}', json={'notes': 'x'}).status_code == 400)
    check('re-classify without a reason is refused', B.post(f'/api/triage/reclassify/{cid}', json={'risk_level': 'Mild'}).status_code == 400)
    check('... and the level is unchanged', sql('SELECT client_risk_level FROM Client WHERE client_id = %s', (cid,))[0]['client_risk_level'] == 'Moderate')

    # ---- Progress notes: editing follows the rule for adding
    B.post(f'/api/progress/{cid}', json={'goal': 'Sleep', 'milestone': 'Week 1', 'notes': 'Started a sleep diary'})
    cp = sql('SELECT cp_id FROM ClinicalProgress WHERE client_id = %s', (cid,))[0]['cp_id']
    check('a progress note cannot be emptied by an edit', B.post(f'/api/progress/edit/{cp}', json={'goal': '', 'notes': ' '}).status_code == 400)
    check('a normal edit still works', B.post(f'/api/progress/edit/{cp}', json={'goal': 'Sleep', 'milestone': 'Week 2', 'notes': 'Better'}).status_code == 200)

    # ---- Reschedule and cancel
    def book(cl, day, time, couns=B_ID):
        r = cl.post('/api/matching/request', json={'counselor_id': couns, 'date': day, 'time': time})
        assert r.status_code == 200, r.get_json()
        return sql('SELECT MAX(appoint_id) AS i FROM Appointment')[0]['i']

    def status(aid):
        return sql('SELECT appoint_status FROM Appointment WHERE appoint_id = %s', (aid,))[0]['appoint_status']

    a1 = book(X, _day(5), '10:00')
    B.post(f'/api/counselor/appointment_response/{a1}', json={'response': 'Accept'})
    slots = {s['time']: s for s in X.get(f'/api/counselor/{B_ID}/busy?date={_day(5)}').get_json()['slots']}
    moving = {s['time']: s for s in X.get(f'/api/counselor/{B_ID}/busy?date={_day(5)}&moving={a1}').get_json()['slots']}
    check('booking: 10:30 is taken by the own session', slots['10:30']['reason'] == 'yours')
    check('rescheduling that session: 10:30 is free', moving['10:30']['free'], moving['10:30'])
    Z, zid, zuid = register('Client Z', 'z@test.com')
    other = {s['time']: s for s in Z.get(f'/api/counselor/{B_ID}/busy?date={_day(5)}&moving={a1}').get_json()['slots']}
    check("another client cannot leave out someone else's session", other['10:30']['reason'] == 'booked', other['10:30'])
    check('rescheduling to the same time is refused', X.post(f'/api/appointment/{a1}/reschedule', json={'date': _day(5), 'time': '10:00'}).status_code == 400)
    r = X.post(f'/api/appointment/{a1}/reschedule', json={'date': _day(5), 'time': '10:30'})
    check('client reschedules: the counselor has to answer', r.status_code == 200 and status(a1) == 'Pending Counselor', r.get_json())
    n = sql("SELECT notification_message AS m FROM Notification WHERE user_id = %s AND notification_title = 'Appointment Reschedule Request'", (B_UID,))
    check('the notification gives HH:MM', n and 'at 10:30. ' in n[0]['m'], n)
    r = B.post(f'/api/appointment/{a1}/reschedule', json={'date': _day(6), 'time': '14:00'})
    check('counselor proposes another time: the client has to answer', r.status_code == 200 and status(a1) == 'Pending Client', r.get_json())
    rowb = [x for x in B.get('/api/counselor/appointments').get_json()['appointments'] if x['appoint_id'] == a1][0]
    check('counselor list says the session can still be changed', rowb['can_cancel'] is True)
    X.post(f'/api/client/appointment_response/{a1}', json={'response': 'Decline'})
    check('a declined session cannot be cancelled', X.post(f'/api/appointment/{a1}/cancel').status_code == 409 and status(a1) == 'Declined')

    a2 = book(X, _day(7), '09:00')
    B.post(f'/api/counselor/appointment_response/{a2}', json={'response': 'Accept'})
    started = datetime.now() - timedelta(minutes=5)
    sql('UPDATE Appointment SET appoint_date = %s, appoint_start_time = %s, appoint_end_time = NULL WHERE appoint_id = %s',
        (started.date(), started.time().replace(microsecond=0), a2))
    check('a started session cannot be rescheduled', X.post(f'/api/appointment/{a2}/reschedule', json={'date': _day(8), 'time': '09:00'}).status_code == 409)
    rowb = [x for x in B.get('/api/counselor/appointments').get_json()['appointments'] if x['appoint_id'] == a2][0]
    check('... and shows no change buttons', rowb['can_cancel'] is False and rowb['needs_outcome'] is True)
    B.post(f'/api/appointment/{a2}/outcome', json={'outcome': 'Completed'})

    # ---- Own feedback in the past sessions
    X.post('/api/feedback', json={'appoint_id': a2, 'rating': 3, 'comment': 'Fine'})
    mine = {x['appoint_id']: x for x in X.get('/api/client/appointments').get_json()['appointments']}
    fb = mine[a2]['feedback']
    check('the client sees their own rating on the session', fb and fb['rating'] == 3 and fb['comment'] == 'Fine', fb)
    check('an unrated session has none', mine[a1]['feedback'] is None)
    X.post(f"/api/feedback/edit/{fb['feedback_id']}", json={'rating': 5, 'comment': 'Very helpful'})
    mine = {x['appoint_id']: x for x in X.get('/api/client/appointments').get_json()['appointments']}
    check('an edited rating is shown', mine[a2]['feedback']['rating'] == 5)

    # ---- The client record shows the same case as the queue
    X.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    open_tid = rows(B)[cid]['triage_id']
    sql("""INSERT INTO TriageRecord (client_id, counselor_id, triage_phase, triage_status, triage_priority)
           VALUES (%s, %s, 'Phase 2: Post-Vital', 'Validated', 'Mild')""", (cid, B_ID))
    page = B.get(f'/client/{cid}').get_data(as_text=True)
    check('client record opens the open case, not a later closed one', f'id="p2DetailTriageId" value="{open_tid}"' in page)

    # ---- One validation covers the older case still open for the same counselor
    Y, yid, yuid = register('Client Y', 'y@test.com')
    Y.post(f'/api/assessments/{yid}', json={'journal': CRISIS})
    A.post(f'/api/accept_client/{yid}')
    first = rows(A)[yid]['triage_id']
    Y.post(f'/api/assessments/{yid}', json={'journal': CRISIS})
    second = rows(A)[yid]['triage_id']
    check('a result after acceptance opens a second case', second != first)
    Y.post(f'/api/chat/{yid}', json={'message': 'Hello'})
    A.post(f'/api/chat/{yid}', json={'message': 'Hi, how are you?'})
    A.post(f'/api/triage/{second}/validate_phase2', json=VALID)
    cases = {x['triage_id']: x['triage_status'] for x in sql('SELECT triage_id, triage_status FROM TriageRecord WHERE client_id = %s', (yid,))}
    check('validating it closes the older open case', cases == {first: 'Archived', second: 'Validated'}, cases)
    check('... with a history entry', len(sql("SELECT 1 FROM TriageHistory WHERE triage_id = %s AND history_action = 'Archived'", (first,))) == 1)
    check('the queue and the record both show the client as validated', rows(A)[yid]['triage_id'] == second
          and 'clinician validated' in A.get(f'/client/{yid}').get_data(as_text=True))

    # ---- Suspending a counselor
    a3 = book(X, _day(9), '11:00')
    B.post(f'/api/counselor/appointment_response/{a3}', json={'response': 'Accept'})
    r = admin.post(f'/api/admin/user/{B_UID}/status', json={'status': 'Suspended'})
    check('suspending a counselor reports what was released', r.status_code == 200 and r.get_json()['released'] == {'cases': 1, 'sessions': 1}, r.get_json())
    case = sql('SELECT counselor_id, triage_status, triage_priority FROM TriageRecord WHERE triage_id = %s', (open_tid,))[0]
    check('their Phase 1 case is back in the shared queue at the same level',
          case == {'counselor_id': None, 'triage_status': 'Pending Validation', 'triage_priority': 'Severe'}, case)
    check('... with a history entry', sql("SELECT 1 FROM TriageHistory WHERE triage_id = %s AND history_action = 'Counselor changed'", (open_tid,)))
    check('... and another counselor sees it', rows(A).get(cid, {}).get('triage_id') == open_tid)
    check('the other counselor is told', 'Cases waiting in the intake queue' in notes_for(A_UID))
    check('the upcoming session is cancelled and the client told', status(a3) == 'Cancelled' and 'Appointment Cancelled' in notes_for(xuid))
    check('a past session is kept', status(a2) == 'Completed')
    check('the client has no counselor on the dashboard', X.get('/api/client/dashboard_summary').get_json()['has_counselor'] is False)
    recs = [x['counselor_id'] for x in X.get(f'/api/matching/recommend/{cid}').get_json()['recommendations']]
    check('a suspended counselor is not suggested', B_ID not in recs and 1 in recs, recs)
    r = X.post('/api/matching/request', json={'counselor_id': B_ID, 'date': _day(10), 'time': '09:00'})
    check('a suspended counselor cannot be booked', r.status_code == 409, r.get_json())

    count = len(notes_for(B_UID))
    Z.post(f'/api/assessments/{zid}', json={'journal': CRISIS})
    check('no triage alert goes to a suspended counselor', len(notes_for(B_UID)) == count and any('Triage' in t for t in notes_for(A_UID)))
    # A case still owned by an inactive counselor (suspended before this rule existed)
    ztid = rows(A)[zid]['triage_id']
    sql('UPDATE TriageRecord SET counselor_id = %s WHERE triage_id = %s', (B_ID, ztid))
    had = len(notes_for(A_UID))
    Z.post(f'/api/assessments/{zid}', json={'journal': CRISIS})
    owner = sql('SELECT counselor_id FROM TriageRecord WHERE triage_id = %s', (ztid,))[0]['counselor_id']
    check('a crisis on a case an inactive counselor owns goes to the shared queue and the active counselors',
          owner is None and len(notes_for(A_UID)) > had, owner)
    admin.post(f'/api/admin/user/{B_UID}/status', json={'status': 'Active'})
    check('suspending a client releases nothing', admin.post(f'/api/admin/user/{zuid}/status', json={'status': 'Suspended'}).get_json()['released'] is None)

    # ---- Incidents and audit entries
    audit = sql("SELECT incident_id FROM SystemIncident WHERE incident_code LIKE 'AUDIT-%%' LIMIT 1")[0]['incident_id']
    check('an audit entry cannot be edited or deleted',
          admin.post(f'/api/admin/incidents/edit/{audit}', json={'error_title': 'x'}).status_code == 404
          and admin.post(f'/api/admin/incidents/delete/{audit}').status_code == 404)
    iid = admin.post('/api/admin/incidents/add', json={'error_title': 'Mail server down', 'affected_service': 'Email'}).get_json()['incident_id']
    got = [i for i in admin.get('/api/admin/uptime_stats').get_json()['downtimes'] if i['incident_id'] == iid]
    check('a logged incident is listed, with no invented duration', got and got[0]['duration'] == 'Not recorded', got)
    check('an incident can be resolved', admin.post(f'/api/admin/incidents/edit/{iid}', json={'incident_status': 'Resolved'}).status_code == 200)
    check('an incident can be deleted', admin.post(f'/api/admin/incidents/delete/{iid}').status_code == 200)

    # ---- The pages have a control for each of these
    client_page = X.get('/client_dashboard').get_data(as_text=True)
    couns_page = A.get('/counselor_dashboard').get_data(as_text=True)
    health = admin.get('/admin/uptime').get_data(as_text=True)
    users = admin.get('/admin_dashboard').get_data(as_text=True)
    check('client dashboard: Reschedule and Edit feedback', 'openReschedule(${app.appoint_id})' in client_page and 'openEditFeedback(${app.appoint_id})' in client_page)
    check('counselor dashboard: Reschedule, Cancel and Withdraw', 'openReschedule(${Number(app.appoint_id)})' in couns_page
          and 'cancelSession(${Number(app.appoint_id)})' in couns_page and "'Withdraw'" in couns_page)
    check('system health: log, edit and delete an incident', all(s in health for s in ('openIncidentModal()', '/api/admin/incidents/edit/', 'deleteIncident(')))
    check('notifications: mark one read and delete', all(s in client_page for s in ('markNotifRead(', 'deleteNotif(')))
    check('users table: an Admins tab, no "Active Clinician" beside a suspended counselor', "filterUsers('Admin', this)" in users and 'Active Clinician' not in users)
    check('no page mentions the old keyword fallback', not any('keyword fallback' in open(os.path.join(root_, f), encoding='utf-8').read()
          for d_ in ('templates', 'modules') for root_, _, fs in os.walk(d_) for f in fs if f.endswith(('.html', '.py'))))

    # ---- Demo accounts are for development only
    import modules.auth_module as auth
    check('login page shows the demo accounts in development', 'Demo accounts' in app.test_client().get('/login').get_data(as_text=True))
    auth._IS_PRODUCTION = True
    check('... and not in production', 'Demo accounts' not in app.test_client().get('/login').get_data(as_text=True))
    auth._IS_PRODUCTION = False
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if results and all(results) else 1)
