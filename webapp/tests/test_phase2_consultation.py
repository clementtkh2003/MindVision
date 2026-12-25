"""Phase 2 validation follows a consultation and confirms the type of issue (17 Dec 2026).

After a counselor accepts a case, Phase 2 validation is refused until the counselor has consulted the client
after the case was assigned (and after its latest raise or validation): a chat in which both have written,
a video call both joined, or a session marked Completed. Validation records the confirmed type (Normal or one
of the 8 issues, stored encrypted) as well as the level. Re-classification is refused while a case is in
Phase 1, so it is no way round Phase 2.
Run: cd webapp && venv/Scripts/python.exe tests/test_phase2_consultation.py
"""
import os
import sys
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_phase2_consult_test'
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
CRISIS = "I can't take this pain anymore. Everyone would be better off without me, I feel completely hopeless."


def check(name, cond, detail=''):
    results.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))


def db():
    return pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, autocommit=True,
                           cursorclass=pymysql.cursors.DictCursor)


def sql(query, args=()):
    with db() as d, d.cursor() as c:
        c.execute(query, args)
        return c.fetchall()


def age_chats(client_id, minutes=90):
    """Moves the client's chat rows into the past, so they come before the case's latest timeline entry
    (avoids depending on two requests falling in different seconds)."""
    sql("UPDATE Chat SET chat_sent_at = chat_sent_at - INTERVAL %s MINUTE "
        "WHERE user_id = (SELECT user_id FROM Client WHERE client_id = %s)", (minutes, client_id))


VALID = {'confirmed_type': 'Suicidal risk', 'validated_priority': 'Severe', 'vital_notes': 'HR 96, poor sleep',
         'clinical_notes': 'Safety plan agreed'}

try:
    import init_db
    init_db.init_db()
    from app import app, socketio
    from backend.crypto_service import decrypt_text

    def login(email, pw):
        cl = app.test_client()
        assert cl.post('/login', json={'email': email, 'password': pw}).status_code == 200, email
        return cl

    A = login('counselor@mindvision.com', 'counselor123')
    admin = login('admin@mindvision.com', 'admin123')

    def row_for(cl, cid):
        rows = [x for x in cl.get('/api/triage_list').get_json()['clients'] if x['client_id'] == cid]
        return rows[0] if rows else {}

    def new_client(name, email):
        cl = app.test_client()
        cid = cl.post('/register', json={'name': name, 'email': email, 'password': 'password123'}).get_json()['client_id']
        cl.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
        return cl, cid

    # ---- 1. Accepting alone is not enough
    X, cid = new_client('Client X', 'x@test.com')
    check('A accepts the intake', A.post(f'/api/accept_client/{cid}').status_code == 200)
    tid = row_for(A, cid)['triage_id']
    r = A.post(f'/api/triage/{tid}/validate_phase2', json=VALID)
    check('Phase 2 straight after accepting is refused (409)', r.status_code == 409 and r.get_json().get('needs_consultation'), r.get_json())
    row = row_for(A, cid)
    check('triage list: no Validate yet, consultation needed', row['can_validate'] is False and row['needs_consultation'] is True, row)
    page = A.get(f'/client/{cid}').get_data(as_text=True)
    check('client page: Validate Phase 2 disabled with the rule',
          'onclick="openPhase2ModalDetail()"' not in page and 'Phase 2 validation opens after you consult the client' in page)
    check('client page: no Re-classify while the case is in Phase 1', 'onclick="openReclassifyModal()"' not in page)
    r = A.post(f'/api/triage/reclassify/{cid}', json={'risk_level': 'Mild', 'notes': 'Looks fine'})
    check('re-classify of a Phase 1 case is refused (409), so it is no way round Phase 2', r.status_code == 409, r.get_json())
    r = admin.post(f'/api/triage/reclassify/{cid}', json={'risk_level': 'Mild', 'notes': 'Looks fine'})
    check('... for an admin too (409)', r.status_code == 409, r.get_json())
    r = admin.post(f'/api/triage/{tid}/validate_phase2', json=VALID)
    check('admin cannot validate before the counselor has consulted the client (409)', r.status_code == 409, r.get_json())

    # ---- 2. A one-way chat is not a consultation
    A.post(f'/api/chat/{cid}', json={'message': 'Hello, I have read your journal. Can we talk?'})
    r = A.post(f'/api/triage/{tid}/validate_phase2', json=VALID)
    check('counselor-only messages do not count (409)', r.status_code == 409, r.get_json())

    # ---- 3. Chat from before the case was assigned does not count
    X.post(f'/api/chat/{cid}', json={'message': 'Yes, thank you.'})
    age_chats(cid)
    r = A.post(f'/api/triage/{tid}/validate_phase2', json=VALID)
    check('a two-way chat from before acceptance does not count (409)', r.status_code == 409, r.get_json())

    # ---- 4. A two-way chat after acceptance opens Phase 2, which needs a confirmed type
    A.post(f'/api/chat/{cid}', json={'message': 'How are you feeling today?'})
    X.post(f'/api/chat/{cid}', json={'message': 'A bit better after talking.'})
    row = row_for(A, cid)
    check('triage list: Validate offered after a two-way chat', row['can_validate'] is True and row['needs_consultation'] is False, row)
    page = A.get(f'/client/{cid}').get_data(as_text=True)
    check('client page: Validate Phase 2 offered and says how the client was consulted',
          'onclick="openPhase2ModalDetail()"' in page and 'Consultation held by chat after' in page)
    r = A.post(f'/api/triage/{tid}/validate_phase2', json={k: v for k, v in VALID.items() if k != 'confirmed_type'})
    check('Phase 2 without a confirmed type is refused (400)', r.status_code == 400, r.get_json())
    r = A.post(f'/api/triage/{tid}/validate_phase2', json={**VALID, 'confirmed_type': 'Eating disorder'})
    check('a type outside Normal + the 8 issues is refused (400)', r.status_code == 400, r.get_json())
    r = A.post(f'/api/triage/{tid}/validate_phase2', json={**VALID, 'confirmed_type': ['Depression']})
    check('a non-text type is refused (400)', r.status_code == 400, r.get_json())
    r = A.post(f'/api/triage/{tid}/validate_phase2', json=VALID)
    body = r.get_json()
    check('Phase 2 succeeds after the consultation', r.status_code == 200 and body.get('confirmed_type') == 'Suicidal risk'
          and body.get('consultation') == 'chat', body)
    stored = sql("SELECT triage_confirmed_type, triage_phase, triage_status FROM TriageRecord WHERE triage_id = %s", (tid,))[0]
    check('confirmed type is stored encrypted on the case', stored['triage_confirmed_type'].startswith('ENC::GCM::v1::')
          and decrypt_text(stored['triage_confirmed_type']) == 'Suicidal risk' and stored['triage_status'] == 'Validated', stored)
    row = row_for(A, cid)
    check('triage list shows the confirmed type', row['triage_confirmed_type'] == 'Suicidal risk', row)
    page = A.get(f'/client/{cid}').get_data(as_text=True)
    check('client page shows the confirmed type and offers Re-classify', 'Confirmed type:' in page and 'Suicidal risk</strong>' in page
          and 'onclick="openReclassifyModal()"' in page)
    hist = A.get(f'/api/triage/history/{cid}').get_json()['history']
    v = [h for h in hist if h['action'] == 'Phase 2 validated'][0]
    check('timeline entry has the confirmed type', v['confirmed_type'] == 'Suicidal risk', v)
    check('re-classify works on the validated case', A.post(f'/api/triage/reclassify/{cid}', json={'risk_level': 'Moderate', 'notes': 'Safety plan in place'}).status_code == 200)

    # ---- 5. Clients never see the confirmed type
    prof = X.get('/api/profile').get_data(as_text=True)
    dash = X.get('/client_dashboard').get_data(as_text=True)
    check('client profile and dashboard do not carry the confirmed type', 'Suicidal risk' not in prof and 'confirmed_type' not in prof
          and 'Confirmed type' not in dash)
    check('client cannot read the triage history (403)', X.get(f'/api/triage/history/{cid}').status_code == 403)

    # ---- 6. A new result after validation opens a new Phase 1 case for the same counselor: it needs its own consultation
    age_chats(cid)
    X.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    row = row_for(A, cid)
    tid2 = row['triage_id']
    check('new crisis journal opens a new Phase 1 case routed to A', tid2 != tid and row['triage_phase'].startswith('Phase 1')
          and row['triage_counselor_id'] == 1 and row['needs_consultation'] is True, row)
    r = A.post(f'/api/triage/{tid2}/validate_phase2', json=VALID)
    check('the new case needs a consultation held after it opened (409)', r.status_code == 409, r.get_json())
    r = A.post(f'/api/triage/{tid}/validate_phase2', json=VALID)
    check('validating the old case again also needs a consultation after its last change (409)', r.status_code == 409, r.get_json())

    # ---- 7. A video call both joined counts
    sc_client = socketio.test_client(app, flask_test_client=X)
    sc_counselor = socketio.test_client(app, flask_test_client=A)
    sc_counselor.emit('rtc_join', {'client_id': cid})
    check('one person alone in the room logs no call', not sql("SELECT 1 FROM Chat WHERE chat_type = 'Video call'"))
    sc_client.emit('rtc_join', {'client_id': cid})
    calls = sql("SELECT counselor_id, chat_role, chat_content FROM Chat WHERE chat_type = 'Video call'")
    check('both in the room: one Video call row, encrypted, in their thread', len(calls) == 1 and calls[0]['counselor_id'] == 1
          and calls[0]['chat_content'].startswith('ENC::GCM::v1::'), calls)
    sc_client.emit('rtc_leave', {})
    sc_client.emit('rtc_join', {'client_id': cid})
    check('a reconnect within 10 minutes is the same call', len(sql("SELECT 1 FROM Chat WHERE chat_type = 'Video call'")) == 1)
    sc_client.disconnect(); sc_counselor.disconnect()
    r = A.post(f'/api/triage/{tid2}/validate_phase2', json={**VALID, 'confirmed_type': 'Depression', 'validated_priority': 'Moderate'})
    check('Phase 2 succeeds after a video call', r.status_code == 200 and r.get_json().get('consultation') == 'video call', r.get_json())

    # ---- 8. A session marked Completed counts
    Y, yid = new_client('Client Y', 'y@test.com')
    A.post(f'/api/accept_client/{yid}')
    ytid = row_for(A, yid)['triage_id']
    check('second client: Phase 2 refused before any consultation (409)', A.post(f'/api/triage/{ytid}/validate_phase2', json=VALID).status_code == 409)
    sql("INSERT INTO Appointment (client_id, counselor_id, appoint_date, appoint_start_time, appoint_end_time, appoint_status) "
        "VALUES (%s, 1, CURDATE(), CURTIME(), ADDTIME(CURTIME(), '00:50:00'), 'Cancelled')", (yid,))
    check('a cancelled session does not count (409)', A.post(f'/api/triage/{ytid}/validate_phase2', json=VALID).status_code == 409)
    sql("UPDATE Appointment SET appoint_status = 'Completed' WHERE client_id = %s", (yid,))
    r = admin.post(f'/api/triage/{ytid}/validate_phase2', json={**VALID, 'confirmed_type': 'Normal', 'validated_priority': 'Mild'})
    check('a Completed session counts (admin validates on the counselor\'s consultation)', r.status_code == 200
          and r.get_json().get('consultation') == 'session' and r.get_json().get('confirmed_type') == 'Normal', r.get_json())

    # ---- 9. Another counselor's chat with the client does not count for this case
    assert admin.post('/api/admin/counselors', json={'name': 'Dr. B', 'email': 'b@test.com', 'password': 'Password-B1',
                                                     'specialization': 'CBT'}).status_code == 201
    B = login('b@test.com', 'Password-B1')
    Z, zid = new_client('Client Z', 'z@test.com')
    B.post(f'/api/accept_client/{zid}')
    ztid = row_for(B, zid)['triage_id']
    zuser = sql("SELECT user_id FROM Client WHERE client_id = %s", (zid,))[0]['user_id']
    sql("INSERT INTO Chat (user_id, counselor_id, chat_content, chat_role) VALUES (%s, 1, 'x', 'Counselor'), (%s, 1, 'y', 'Client')",
        (zuser, zuser))
    check('a two-way chat with a different counselor does not count (409)',
          B.post(f'/api/triage/{ztid}/validate_phase2', json=VALID).status_code == 409)

    # ---- 10. The dashboard dialog asks for the type too
    dash = A.get('/counselor_dashboard').get_data(as_text=True)
    sel = dash.split('id="p2ConfirmedType"')[1].split('</select>')[0]
    check('dashboard Phase 2 dialog: confirmed type, unanswered, Normal + 8 issues',
          'value="" selected disabled' in sel and sel.count('<option') == 10 and 'Suicidal risk' in sel, sel)
    check('dashboard sends the confirmed type', 'JSON.stringify({ confirmed_type, validated_priority' in dash)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
