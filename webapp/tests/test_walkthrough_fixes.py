"""Fixes from the 2 Dec 2026 walkthrough (Documentation/System_walkthrough_2026-12-02.md).

1  "Recalculate AI profile" is a summary only: it never raises or lowers the client's level, logs nothing,
   and lists DASS-21 as its own instrument.
2-4 API dates are local 'YYYY-MM-DD HH:MM:SS' (no RFC 822 'GMT' text).
5-7 Questionnaire forms start unanswered and report server errors; a submitted journal hides "Resume draft".
8  Clients are told "A counselor" was alerted (the alert may have gone to the shared intake queue).
9  The client record offers only the actions the server allows (an unaccepted intake is read-only; Phase 2
   opens after a consultation and Re-classify only once the case is validated, 17 Dec 2026).
10 The Phase 2 notes box starts empty; the automated Phase 1 notes are shown above it for reference.
11 The progress-note form says the client can read the notes.
12 The PHQ-9 alert gives the level and score only, never the words "suicidal ideation".
Run: cd webapp && venv/Scripts/python.exe tests/test_walkthrough_fixes.py
"""
import os
import re
import sys
import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_walkthrough_fixes_test'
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
LOCAL = re.compile(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
CRISIS = "I can't take this pain anymore. Everyone would be better off without me, I feel completely hopeless."


def check(name, cond, detail=''):
    results.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))


def db():
    return pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, autocommit=True,
                           cursorclass=pymysql.cursors.DictCursor)


def level(cid):
    with db() as d, d.cursor() as c:
        c.execute('SELECT client_risk_level FROM Client WHERE client_id = %s', (cid,))
        return c.fetchone()['client_risk_level']


def history_count(cid):
    with db() as d, d.cursor() as c:
        c.execute('SELECT COUNT(*) n FROM TriageHistory WHERE client_id = %s', (cid,))
        return c.fetchone()['n']


try:
    import init_db
    init_db.init_db()
    from app import app

    C = app.test_client()   # demo counselor; owns the demo client's (client_id 1) case
    assert C.post('/login', json={'email': 'counselor@mindvision.com', 'password': 'counselor123'}).status_code == 200
    K = app.test_client()   # demo client
    assert K.post('/login', json={'email': 'client@mindvision.com', 'password': 'client123'}).status_code == 200

    # ---- 1. Recalculate never changes the level ----
    K.post('/api/assessments/phq9/1', json={'answers': [0] * 9})
    K.post('/api/assessments/dass21/1', json={'answers': [0] * 21})
    # The demo case is in Phase 1: the seeded two-way chat is the consultation, so the counselor confirms it in
    # Phase 2; re-classification works on the validated case
    r = C.post('/api/triage/1/validate_phase2', json={'confirmed_type': 'Anxiety', 'validated_priority': 'Moderate',
                                                       'vital_notes': 'HR 80', 'clinical_notes': 'Plan agreed'})
    check('seeded demo case: Phase 2 after the seeded two-way chat', r.status_code == 200, r.get_json())
    C.post('/api/triage/reclassify/1', json={'risk_level': 'Severe', 'notes': 'Counselor judgement'})
    before = history_count(1)
    r = C.post('/api/ai/recalculate_profile/1').get_json()
    check('recalculate with low scores suggests a lower level', r.get('longitudinal_risk_level') in ('Minimal', 'Mild'), r)
    check('... but the counselor-set Severe stays', level(1) == 'Severe' and r.get('client_risk_level') == 'Severe'
          and r.get('applied') is False, (level(1), r))
    check('... and nothing is logged in triage history', history_count(1) == before)
    check('DASS-21 is its own instrument, not "Other"', r.get('instrument_breakdown', {}).get('DASS-21') == 1
          and 'Other' not in r.get('instrument_breakdown', {}), r.get('instrument_breakdown'))

    K.post('/api/assessments/phq9/1', json={'answers': [3] * 9})       # raises to Severe at submission
    K.post('/api/assessments/phq9/1', json={'answers': [3] * 9})
    # The new results open a new Phase 1 case: the counselor consults again and confirms it in Phase 2
    C.post('/api/chat/1', json={'message': 'I saw your new check-ins. Can we talk?'})
    K.post('/api/chat/1', json={'message': 'Yes, I am managing.'})
    new_tid = [x for x in C.get('/api/triage_list').get_json()['clients'] if x['client_id'] == 1][0]['triage_id']
    r = C.post(f'/api/triage/{new_tid}/validate_phase2', json={'confirmed_type': 'Anxiety', 'validated_priority': 'Mild',
                                                               'vital_notes': 'HR 78', 'clinical_notes': 'Seen in session; improving'})
    check('the new case is validated after a new two-way chat', new_tid != 1 and r.status_code == 200, (new_tid, r.get_json()))
    before = history_count(1)
    r = C.post('/api/ai/recalculate_profile/1').get_json()
    check('recalculate with high scores suggests a higher level', r.get('longitudinal_risk_level') in ('Moderate', 'Severe'), r)
    check('... but the counselor-set Mild stays', level(1) == 'Mild' and r.get('client_risk_level') == 'Mild', (level(1), r))
    check('... and nothing is logged in triage history', history_count(1) == before)

    # ---- 2-4. Dates ----
    C.post('/api/chat/1', json={'message': 'Hello from the walkthrough test', 'counselor_id': 1})
    C.post('/api/progress/1', json={'goal': 'Sleep', 'milestone': 'Week 1', 'notes': 'Routine agreed'})
    journals = C.get('/api/journals/1')
    chat = C.get('/api/chat/1')
    progress = C.get('/api/progress/1')
    queue = C.get('/api/triage_list')
    j_dates = [x['ca_submitted_at'] for x in journals.get_json()['journals']]
    check('journal dates are local YYYY-MM-DD HH:MM:SS', j_dates and all(LOCAL.match(d) for d in j_dates), j_dates[:2])
    sent = [m['chat_sent_at'] for m in chat.get_json()['messages']]
    check('chat dates are local YYYY-MM-DD HH:MM:SS', sent and all(LOCAL.match(d) for d in sent), sent)
    check("chat time part reads HH:MM",re.match(r'^\d{2}:\d{2}$', sent[0].split(' ')[1][:5]), sent[0])
    cp = [p['cp_time'] for p in progress.get_json()['progress']]
    check('progress note dates are local YYYY-MM-DD HH:MM:SS', cp and all(LOCAL.match(d) for d in cp), cp)
    row = [x for x in queue.get_json()['clients'] if x['client_id'] == 1][0]
    check('triage queue validated date is local', LOCAL.match(row.get('triage_validated_at') or ''), row.get('triage_validated_at'))
    check('no "GMT" date text in these responses', not any('GMT' in x.get_data(as_text=True) for x in (journals, chat, progress, queue)))

    # ---- 12 and 8. PHQ-9 alert text and the client's wording ----
    X = app.test_client()
    xid = X.post('/register', json={'name': 'Client X', 'email': 'x@test.com', 'password': 'password123'}).get_json()['client_id']
    r = X.post(f'/api/assessments/phq9/{xid}', json={'answers': [2, 2, 2, 2, 2, 2, 2, 2, 1]}).get_json()   # 17, item 9 = 1
    check('client is told "A counselor has been told" (no counselor assigned yet)',
          'A counselor has been told' in r.get('client_message', '') and r.get('counselor_notified') is True, r.get('client_message'))
    with db() as d, d.cursor() as c:
        c.execute("SELECT notification_title t, notification_message m FROM Notification WHERE notification_type = 'Triage' "
                  "ORDER BY notification_id DESC LIMIT 1")
        n = c.fetchone()
        c.execute("SELECT COUNT(*) k FROM Notification WHERE notification_title LIKE '%%uicid%%' OR notification_message LIKE '%%uicid%%'")
        suicid = c.fetchone()['k']
    check('PHQ-9 alert gives level and score', n['t'] == 'Critical Triage Alert (Severe PHQ-9 Result)'
          and 'Severe result (score 17/27' in n['m'], n)
    check('no notification mentions suicide', suicid == 0, suicid)

    # ---- 9-11. Client record for an intake nobody has accepted, then after accepting ----
    X.post(f'/api/assessments/{xid}', json={'journal': CRISIS})
    page = C.get(f'/client/{xid}').get_data(as_text=True)
    check('unaccepted intake: Accept case is offered', 'onclick="acceptClient()"' in page)
    for label, marker in (('Validate Phase 2', 'onclick="openPhase2ModalDetail()"'), ('Re-classify', 'onclick="openReclassifyModal()"'),
                          ('Recalculate', 'onclick="recalculateProfile()"'), ('chat box', 'id="chatBox"'),
                          ('video link', f'href="/video_consult/{xid}"'), ('Add note', 'Add note</button>')):
        check(f'unaccepted intake: no {label}', marker not in page)
    check('unaccepted intake: read-only note shown', 'nobody has accepted yet' in page)
    notes_box = page.split('id="p2DetailClinicalNotes"')[1].split('</textarea>')[0]
    check('Phase 2 rationale box starts empty', notes_box.rstrip().endswith('required>'), notes_box[-80:])
    check('Phase 1 notes shown for reference in the Phase 2 dialog', 'Phase 1 notes: ' in page)

    assert C.post(f'/api/accept_client/{xid}').status_code == 200
    page = C.get(f'/client/{xid}').get_data(as_text=True)
    for label, marker in (('Recalculate', 'onclick="recalculateProfile()"'), ('chat box', 'id="chatBox"'),
                          ('video link', f'href="/video_consult/{xid}"'), ('Add note', 'Add note</button>')):
        check(f'accepted case: {label} offered', marker in page)
    check('accepted case before a consultation: Validate Phase 2 disabled, with the rule',
          'onclick="openPhase2ModalDetail()"' not in page and 'Phase 2 validation opens after you consult the client' in page)
    check('accepted case in Phase 1: no Re-classify (Phase 2 comes first)', 'onclick="openReclassifyModal()"' not in page)
    C.post(f'/api/chat/{xid}', json={'message': 'Hello, I have read your journal.'})
    X.post(f'/api/chat/{xid}', json={'message': 'Thank you.'})
    page = C.get(f'/client/{xid}').get_data(as_text=True)
    check('after a two-way chat: Validate Phase 2 offered', 'onclick="openPhase2ModalDetail()"' in page)
    type_select = page.split('id="p2DetailConfirmedType"')[1].split('</select>')[0]
    check('Phase 2 dialog asks for the confirmed type, unanswered, Normal + 8 issues',
          'value="" selected disabled' in type_select and type_select.count('<option') == 10, type_select)
    check('accepted case: no read-only note', 'nobody has accepted yet' not in page)
    check('progress-note form says the client can read the notes', 'The client can read these notes' in page)
    dash = C.get('/counselor_dashboard').get_data(as_text=True)
    check('dashboard Phase 2 dialog no longer copies the Phase 1 notes into the rationale box',
          "getElementById('p2ClinicalNotes').value = client.triage_notes" not in dash)

    A = app.test_client()
    assert A.post('/login', json={'email': 'admin@mindvision.com', 'password': 'admin123'}).status_code == 200
    page = A.get(f'/client/{xid}').get_data(as_text=True)
    check('admin on a Phase 1 case: Validate Phase 2 offered (the counselor consulted), no Re-classify, no chat',
          'onclick="openPhase2ModalDetail()"' in page and 'onclick="openReclassifyModal()"' not in page and 'id="chatBox"' not in page)

    # ---- 5-7. Client dashboard script ----
    dash = X.get('/client_dashboard').get_data(as_text=True)
    check("questionnaire options are not pre-selected", "opt.val === 0 ? 'checked'" not in dash and 'collectAnswers' in dash)
    check('PHQ-9, GAD-7 and DASS-21 use the checked submit', all(f"submitQuestionnaire(e, {k}" in dash for k in ('PHQ9_ITEMS', 'GAD7_ITEMS', 'DASS21_ITEMS')))
    check('a submitted journal hides "Resume draft"', "window.savedDraftJournal = null" in dash)
    check('crisis dialog says "A counselor"', 'A counselor has also been alerted' in dash and 'Your counselor has also been alerted' not in dash)
    r = X.post(f'/api/assessments/phq9/{xid}', json={'answers': [0] * 8})
    check('server still refuses an incomplete PHQ-9 (400) with a message', r.status_code == 400 and r.get_json().get('error'), r.get_json())
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
