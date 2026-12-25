"""
My journal (clients read their own entries) and how a session is held (Video call / Chat / In person) with its
join button, both added on 20 Dec 2026 (designs C and C of the usability check).
Run from webapp/: MV_SKIP_EMAIL_VERIFICATION=1 venv/Scripts/python.exe tests/test_journal_and_meeting.py
"""
import os
import sys
import pymysql
from datetime import date, datetime, timedelta

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_journal_meeting_test'
os.environ['DB_NAME'] = TEST_DB
os.environ.setdefault('MV_SKIP_EMAIL_VERIFICATION', '1')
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
    from modules.common import session_timing, time_str, get_db

    def login(email, pw):
        cl = app.test_client()
        r = cl.post('/login', json={'email': email, 'password': pw})
        assert r.status_code == 200, r.get_json()
        return cl

    client = login('client@mindvision.com', 'client123')
    counselor = login('counselor@mindvision.com', 'counselor123')
    admin = login('admin@mindvision.com', 'admin123')

    # ------------------------------------------------------------------ My journal
    page = client.get('/client_dashboard').get_data(as_text=True)
    check('client menu has My journal', 'href="/my_journal"' in page)
    r = client.get('/my_journal')
    check('client opens My journal', r.status_code == 200 and 'id="jrList"' in r.get_data(as_text=True))
    check('counselor cannot open My journal', counselor.get('/my_journal').status_code in (302, 403))

    before = client.get('/api/client/journals').get_json()['entries']
    text = 'Walked by the river after work today and felt calmer than last week.'
    r = client.post('/api/assessments/1', json={'journal': text})
    check('client submits a journal entry', r.status_code == 200, r.get_json())
    client.post('/api/assessments/draft/1', json={'type': 'NLP_Journal', 'journal': 'unfinished draft text'})
    entries = client.get('/api/client/journals').get_json()['entries']
    check('the new entry is listed first', entries and entries[0]['text'] == text and entries[0]['readable'], entries[:1])
    check('one more entry than before (the draft is not listed)', len(entries) == len(before) + 1, (len(before), len(entries)))
    check('no AI output is sent to the client',
          all(set(e) == {'id', 'submitted_at', 'text', 'readable'} for e in entries), entries[:1])
    check('entries are newest first', [e['submitted_at'] for e in entries] == sorted([e['submitted_at'] for e in entries], reverse=True))
    check('counselor cannot use the client journal route', counselor.get('/api/client/journals').status_code in (302, 403))
    check('admin cannot use the client journal route', admin.get('/api/client/journals').status_code in (302, 403))

    other = app.test_client()
    other.post('/register', json={'name': 'Other Client', 'email': 'other.journal@test.com',
                                  'password': 'password123', 'confirm_password': 'password123'})
    other = login('other.journal@test.com', 'password123')
    check("another client sees none of this client's entries", other.get('/api/client/journals').get_json()['entries'] == [])

    # An entry that can no longer be decrypted is listed without its text
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO ClinicalAssessment (client_id, ca_type, ca_journal, ca_status, ca_submitted_at)
                           VALUES (1, 'NLP_Journal', 'ENC::GCM::v1::AAAA', 'Completed', NOW() - INTERVAL 400 DAY)""")
        conn.commit()
    finally:
        conn.close()
    last = client.get('/api/client/journals').get_json()['entries'][-1]
    check('an unreadable entry is marked and its text left out', last['readable'] is False and last['text'] == '', last)

    # ------------------------------------------------------------------ Meeting type and join window
    day = (date.today() + timedelta(days=4)).isoformat()
    r = client.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '09:00', 'meeting_type': 'Chat'})
    check('client requests a chat session', r.status_code == 200 and r.get_json().get('meeting_type') == 'Chat', r.get_json())
    r = client.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '15:00', 'meeting_type': 'Phone'})
    check('an unknown meeting type is refused (400)', r.status_code == 400, r.get_json())
    r = client.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '17:00'})
    check('no meeting type means a video call', r.status_code == 200 and r.get_json().get('meeting_type') == 'Video call', r.get_json())

    capp = counselor.get('/api/counselor/appointments').get_json()['appointments']
    chat = [a for a in capp if a['appoint_date'] == day and a['meeting_type'] == 'Chat']
    check('counselor sees the request as Chat', len(chat) == 1 and chat[0]['appoint_status'] == 'Pending Counselor', chat)
    check('a session before 10:00 is sent zero-padded', chat and chat[0]['appoint_start_time'] == '09:00:00', chat[:1])
    notes = counselor.get('/api/notifications').get_json()['notifications']
    check('the request notification names the chat session',
          any('requested a chat session on ' + day + ' at 09:00' in n['notification_message'] for n in notes))
    check('a pending request is not joinable', chat and not chat[0]['upcoming'] and not chat[0]['join_open'])
    counselor.post(f"/api/counselor/appointment_response/{chat[0]['appoint_id']}", json={'response': 'Accept'})
    mine = [a for a in client.get('/api/client/appointments').get_json()['appointments'] if a['appoint_id'] == chat[0]['appoint_id']]
    check('once accepted it is upcoming but not open yet',
          mine and mine[0]['upcoming'] and not mine[0]['join_open'] and mine[0]['join_opens_at'] == f'{day} 08:50', mine[:1])

    r = counselor.post('/api/counselor/arrange_appointment',
                       json={'client_id': 1, 'date': (date.today() + timedelta(days=5)).isoformat(), 'time': '11:00', 'meeting_type': 'In person'})
    check('counselor arranges an in-person session', r.status_code == 200 and r.get_json().get('meeting_type') == 'In person', r.get_json())
    cnotes = client.get('/api/notifications').get_json()['notifications']
    check('the invitation names the in-person session', any('arranged an in-person session' in n['notification_message'] for n in cnotes))

    # A video call agreed for five minutes from now: open on both sides
    soon = datetime.now() + timedelta(minutes=5)
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO Appointment (client_id, counselor_id, appoint_date, appoint_start_time, appoint_end_time,
                                                    appoint_type, appoint_status)
                           VALUES (1, 1, %s, %s, %s, 'Video call', 'Scheduled')""",
                        (soon.date(), soon.strftime('%H:%M:00'), (soon + timedelta(minutes=50)).strftime('%H:%M:00')))
            live_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    if soon.date() == (soon + timedelta(minutes=50)).date():
        live_c = [a for a in client.get('/api/client/appointments').get_json()['appointments'] if a['appoint_id'] == live_id]
        live_k = [a for a in counselor.get('/api/counselor/appointments').get_json()['appointments'] if a['appoint_id'] == live_id]
        check('a video call starting in 5 minutes is open for the client', live_c and live_c[0]['join_open'], live_c[:1])
        check('and for the counselor', live_k and live_k[0]['join_open'], live_k[:1])
        summary = client.get('/api/client/dashboard_summary').get_json()['next_session']
        check('the Next session card gives its time and type',
              summary and summary['meeting_type'] == 'Video call' and summary['start_time'] == soon.strftime('%H:%M'), summary)
    else:
        print('SKIP live-session checks (a session 5 minutes from now would cross midnight)')

    # session_timing at fixed times
    row = lambda **k: dict({'appoint_status': 'Scheduled', 'appoint_date': date(2026, 12, 21),
                            'appoint_start_time': timedelta(hours=10), 'appoint_end_time': timedelta(hours=10, minutes=50),
                            'appoint_type': 'Video call'}, **k)
    at = lambda h, m: datetime(2026, 12, 21, h, m)
    check('closed 11 minutes before', not session_timing(row(), at(9, 49))['join_open'])
    check('open 10 minutes before', session_timing(row(), at(9, 50))['join_open'])
    check('open during the session', session_timing(row(), at(10, 30))['join_open'])
    check('closed and no longer upcoming at the end',
          not session_timing(row(), at(10, 50))['join_open'] and not session_timing(row(), at(10, 50))['upcoming'])
    check('no end time: 50 minutes assumed', session_timing(row(appoint_end_time=None), at(10, 49))['join_open']
          and not session_timing(row(appoint_end_time=None), at(10, 50))['join_open'])
    check('a session with no type is shown as a video call', session_timing(row(appoint_type=None), at(9, 0))['meeting_type'] == 'Video call')
    check('only agreed sessions can be joined', not session_timing(row(appoint_status='Pending Client'), at(10, 0))['join_open']
          and not session_timing(row(appoint_status='Completed'), at(10, 0))['join_open'])
    check("time_str pads '9:05:00'", time_str(timedelta(hours=9, minutes=5)) == '09:05:00' and time_str('9:05') == '09:05:00')

    # Pages
    page = client.get('/client_dashboard').get_data(as_text=True)
    check('booking dialog asks how to meet', 'name="bookMeet"' in page and 'value="In person"' in page)
    check('Find a specialist asks too', 'name="matchMeet"' in page)
    page = counselor.get('/counselor_dashboard').get_data(as_text=True)
    check('arrange dialog asks how to meet', 'name="arrangeMeet"' in page)
    check('counselor dashboard lists upcoming sessions', 'id="upcomingSessionList"' in page)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
