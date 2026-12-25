"""Second round of the 20 Dec 2026 usability check (the user chose designs B, B and B):
- the counselor's score trend: one line per questionnaire, and "Summarise score trend" compares a questionnaire only
  with itself;
- the background answers give the depression severity a second reading, "with background" (display only);
- "Book a session" shows the counselor's taken times and offers only free start times;
- the triage queue is one card per case;
- requests that used to fail silently now say why.
Run from webapp/: MV_SKIP_EMAIL_VERIFICATION=1 venv/Scripts/python.exe tests/test_trend_booking_triage.py
"""
import os
import sys
import pymysql
from datetime import date, timedelta

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_trend_booking_test'
os.environ['DB_NAME'] = TEST_DB
os.environ.setdefault('MV_SKIP_EMAIL_VERIFICATION', '1')
WEBAPP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WEBAPP)
sys.path.insert(0, os.path.join(WEBAPP, 'backend'))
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


def _day(n):
    return (date.today() + timedelta(days=n)).isoformat()


DEPRESSED = ("For the past few weeks I have felt empty almost every day. I stopped going to class, I sleep until the "
             "afternoon and I still feel tired. Nothing I used to enjoy matters anymore and I keep thinking I have let "
             "my family down.")
EXAMPLE = {'Minimal': 0.073, 'Mild': 0.447, 'Moderate': 0.279, 'Severe': 0.201}

try:
    # ------------------------------------------------------------------ background answers (no model needed)
    import background_context as bc
    r = bc.adjust(EXAMPLE, {'age_group': '18–24', 'gender': 'Female',
                            'employment_status': 'Unemployed and looking for a job'})
    check('example: odds ratio 1.305 for 18-24, female, unemployed and looking', abs(r['odds_ratio'] - 1.305) < 0.001, r)
    check('... Moderate + Severe rise, Minimal + Mild fall, sum stays 1',
          r['probabilities']['Moderate'] > EXAMPLE['Moderate'] and r['probabilities']['Mild'] < EXAMPLE['Mild']
          and abs(sum(r['probabilities'].values()) - 1) < 0.001, r['probabilities'])
    check('... within each half the ratio is kept',
          abs(r['probabilities']['Severe'] / r['probabilities']['Moderate'] - EXAMPLE['Severe'] / EXAMPLE['Moderate']) < 0.01)
    check('... level is the largest adjusted probability (Mild here)', r['level'] == 'Mild', r['level'])
    check('all "Prefer not to say": no second reading',
          bc.adjust(EXAMPLE, {'age_group': 'Prefer not to say', 'gender': 'Prefer not to say',
                              'employment_status': 'Prefer not to say'}) is None)
    r = bc.adjust(EXAMPLE, {'age_group': '30–39', 'gender': 'Other', 'employment_status': 'Unemployed'})
    check('gender "Other" and old employment answers are left out (only age counts)',
          r and [f['question'] for f in r['factors']] == ['Age group'], r and r['factors'])
    check('a group at the all-adult share (30-39, 33%) changes nothing', r and abs(r['odds_ratio'] - 1) < 1e-9
          and all(abs(r['probabilities'][k] - EXAMPLE[k]) < 1e-4 for k in EXAMPLE), r)
    r = bc.adjust(EXAMPLE, {'age_group': '70–79', 'employment_status': 'Retired'})
    check('older and retired: odds ratio below 1, Moderate + Severe fall',
          r['odds_ratio'] < 1 and r['probabilities']['Moderate'] + r['probabilities']['Severe'] < 0.48, r)
    check('a hyphen instead of an en dash is read ("18-24")', bc.factors({'age_group': '18-24'})[0]['answer'] == '18–24')
    note = bc.summary(bc.adjust(EXAMPLE, {'age_group': '18–24'}))
    check('the unencrypted factor note names the source and groups but no severity level',
          'Global Flourishing Study' in note and '18–24' in note
          and not any(f' {l} ' in note.replace('Moderate or Severe', '') for l in ('Minimal', 'Mild', 'Moderate', 'Severe')), note)

    # ------------------------------------------------------------------ app
    import init_db
    init_db.init_db()
    from app import app
    from modules.common import get_db, risk_analyzer_model

    def login(email, pw):
        cl = app.test_client()
        res = cl.post('/login', json={'email': email, 'password': pw})
        assert res.status_code == 200, res.get_json()
        return cl

    def register(name, email):
        app.test_client().post('/register', json={'name': name, 'email': email, 'password': 'password123',
                                                  'confirm_password': 'password123'})
        cl = app.test_client()
        res = cl.post('/login', json={'email': email, 'password': 'password123'})
        assert res.status_code == 200, res.get_json()
        return cl, res.get_json()['client_id']

    client = login('client@mindvision.com', 'client123')
    counselor = login('counselor@mindvision.com', 'counselor123')
    admin = login('admin@mindvision.com', 'admin123')

    def latest_profile(cid):
        journals = admin.get(f'/api/journals/{cid}').get_json()['journals']
        j = [x for x in journals if x['ca_type'] == 'NLP_Journal'][0]
        return j['ca_id'], j['risk_profile']

    def demo_row(ca_id):
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT demographic_context_applied, demographic_factor_notes FROM AIRiskProfile WHERE ca_id = %s",
                            (ca_id,))
                return cur.fetchone()
        finally:
            conn.close()

    r = client.post('/api/client/demographics', json={'age_group': '18–24', 'gender': 'Female',
                                                     'employment_status': 'Unemployed and looking for a job'})
    check('client saves background answers', r.status_code == 200, r.get_json())
    res = client.post('/api/assessments/1', json={'journal': DEPRESSED})
    body = res.get_json()
    check("the client's response has no severity or background", res.status_code == 200
          and 'severity' not in str(body) and 'background' not in str(body).lower(), body)
    ca_id, prof = latest_profile(1)
    sev = prof.get('severity') or {}
    bg = sev.get('background')
    check('a Depression journal stores the second reading, profile version 3.3',
          prof.get('version') == '3.3' and prof.get('primary_type') == 'Depression' and bg is not None, prof.get('primary_type'))
    check('... with the three answered groups and an odds ratio above 1',
          bg and [f['question'] for f in bg['factors']] == ['Age group', 'Employment', 'Gender'] and bg['odds_ratio'] > 1, bg)
    alone = risk_analyzer_model.analyze_journal(DEPRESSED)
    check('the reading from the text, the types and triage are the same as without the answers',
          alone['severity']['probabilities'] == sev['probabilities'] and alone['level'] == prof['triage']['level']
          and [t['type'] for t in alone['profile']['types']] == [t['type'] for t in prof['types']])
    row = demo_row(ca_id)
    check('AIRiskProfile marks the background as used, with the factor note',
          row['demographic_context_applied'] == 1 and 'Global Flourishing Study' in (row['demographic_factor_notes'] or ''), row)
    check('the client gets no profile in their journal list',
          all(set(e) == {'id', 'submitted_at', 'text', 'readable'} for e in client.get('/api/client/journals').get_json()['entries']))

    client.post('/api/client/demographics', json={'age_group': 'Prefer not to say', 'gender': 'Prefer not to say',
                                                 'employment_status': 'Prefer not to say', 'responded': True})
    client.post('/api/assessments/1', json={'journal': DEPRESSED})
    ca_id2, prof2 = latest_profile(1)
    check('"Prefer not to say" for all: severity from the text only', ca_id2 != ca_id
          and (prof2.get('severity') or {}).get('probabilities') and 'background' not in prof2['severity'])
    check('... and AIRiskProfile says no background was used', demo_row(ca_id2)['demographic_context_applied'] == 0)

    page = client.get('/client_dashboard').get_data(as_text=True)
    check('the About me window no longer says the answers change nothing',
          'do not change how your journal entries' not in page and 'Your counselor sees them as background' in page)
    page = app.test_client().get('/register').get_data(as_text=True)
    check('sign-up says how the answers are used', 'not used to score your journals' not in page
          and 'Your counselor sees these answers as background' in page)
    page = counselor.get('/client/1').get_data(as_text=True)
    check('client record draws the two readings', 'With background' in page and 'sev-row' in page)

    # ------------------------------------------------------------------ busy times when booking
    day = _day(20)
    data = client.get(f'/api/counselor/1/busy?date={day}').get_json()
    check('a free day: 18 start times from 09:00 to 17:30, all free',
          len(data['slots']) == 18 and data['slots'][0]['time'] == '09:00' and data['slots'][-1]['time'] == '17:30'
          and all(s['free'] for s in data['slots']) and data['session_minutes'] == 50, data)
    r = client.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '10:00', 'meeting_type': 'Chat'})
    check('client requests 10:00', r.status_code == 200, r.get_json())
    data = client.get(f'/api/counselor/1/busy?date={day}').get_json()
    slots = {s['time']: s for s in data['slots']}
    check('the requester sees 10:00-10:50 as their own session',
          data['busy'] == [{'start': '10:00', 'end': '10:50', 'whose': 'yours'}], data['busy'])
    check('... 09:30, 10:00 and 10:30 are taken (yours); 09:00 and 11:00 are free',
          [slots[t]['reason'] for t in ('09:30', '10:00', '10:30')] == ['yours'] * 3
          and slots['09:00']['free'] and slots['11:00']['free'], slots)

    other, other_id = register('Other Booker', 'other.booker@test.com')
    data = other.get(f'/api/counselor/1/busy?date={day}').get_json()
    check("another client sees the same time as the counselor's, with no client details",
          data['busy'] == [{'start': '10:00', 'end': '10:50', 'whose': 'counselor'}]
          and {s['time']: s for s in data['slots']}['10:00']['reason'] == 'booked', data['busy'])
    r = other.post('/api/matching/request', json={'counselor_id': 1, 'date': day, 'time': '10:30'})
    check('the server still refuses a clash (409)', r.status_code == 409, r.status_code)
    check('a past date: every start time is past',
          all(s['reason'] == 'past' for s in other.get(f'/api/counselor/1/busy?date={_day(-1)}').get_json()['slots']))
    check('a bad date is refused (400)', other.get('/api/counselor/1/busy?date=23-12-2026').status_code == 400)
    check('an unknown counselor is refused (404)', other.get(f'/api/counselor/999/busy?date={day}').status_code == 404)
    check('only clients use it (counselor refused)', counselor.get(f'/api/counselor/1/busy?date={day}').status_code in (302, 403))

    page = client.get('/client_dashboard').get_data(as_text=True)
    check('Book a session offers start-time buttons, not a free time box',
          'id="bookSlots"' in page and 'type="hidden" id="bookTime"' in page and 'type="time" id="bookTime"' not in page)
    check('Find a specialist marks each counselor free or booked', 'markMatchAvailability' in page and 'data-counselor=' in page)

    # ------------------------------------------------------------------ score trend
    trend, tid = register('Trend Client', 'trend.client@test.com')
    trend.post(f'/api/assessments/phq9/{tid}', json={'answers': [0] * 9})
    trend.post(f'/api/assessments/gad7/{tid}', json={'answers': [3] * 7})
    s = admin.post(f'/api/ai/recalculate_profile/{tid}').get_json()
    check('PHQ-9 0 then GAD-7 21 is not read as getting worse (each questionnaire once)',
          s['trajectory'] == 'Baseline Active' and s['trajectories'] == {}, s)
    trend.post(f'/api/assessments/phq9/{tid}', json={'answers': [3] * 9})
    s = admin.post(f'/api/ai/recalculate_profile/{tid}').get_json()
    check('PHQ-9 0 then 27: PHQ-9 deteriorating, the overall trajectory follows',
          s['trajectories'] == {'PHQ-9': 'Deteriorating'} and s['trajectory'] == 'Deteriorating', s)
    page = counselor.get('/client/1').get_data(as_text=True)
    check('trend chart: one line per questionnaire, joined only within it',
          'TREND_SCALES' in page and "'DASS-21': { max: 126" in page and 'spanGaps: true' in page
          and 'id="trajectoryBadges"' in page and '(not done yet)' in page)
    css = app.test_client().get('/static/style.css').get_data(as_text=True)
    check('each questionnaire has its own colour token', all(t in css for t in ('--chart-phq9', '--chart-gad7', '--chart-dass21')))

    # ------------------------------------------------------------------ no silent failures
    dash = client.get('/client_dashboard').get_data(as_text=True)
    check('a shared postAction helper says why a request failed', 'async function postAction(' in dash
          and "alert(data.error || data.message || failMessage" in dash)
    check('Accept, Decline and Cancel use it', 'postAction(`/api/client/appointment_response/${appointId}`' in dash
          and 'postAction(`/api/appointment/${appointId}/cancel`' in dash
          and 'await fetch(`/api/appointment/${appointId}/cancel`' not in dash)
    rec = counselor.get('/client/1').get_data(as_text=True)
    check('progress notes, record delete and chat on the client record use it too',
          all(f'postAction(`{u}' in rec for u in ('/api/progress/${clientId}', '/api/progress/edit/${cp_id}',
                                                   '/api/progress/delete/${cp_id}', '/api/assessments/${ca_id}/delete',
                                                   '/api/chat/${clientId}', '/api/chat/delete/${chatId}')))
    r = client.post('/api/client/appointment_response/99999', json={'response': 'Accept'})
    check('the server answers a bad Accept with an error the helper can show', r.status_code >= 400 and r.get_json().get('error'))

    # ------------------------------------------------------------------ triage queue cards
    dash = counselor.get('/counselor_dashboard').get_data(as_text=True)
    check('the queue is one card per case, not a table',
          'class="case-list" id="triageBody"' in dash and 'class="triage-table"' not in dash and 'function triageCard(' in dash)
    check('every action has a word: Re-classify, Triage notes, Start video call, Open chat',
          all(w in dash for w in ('ti-adjustments" aria-hidden="true"></i>Re-classify', '</i>Triage notes</button>',
                                   '</i>Start video call</a>', '</i>Open chat</a>')))
    check('the notes say Observations, not Vitals', '<strong>Observations:</strong>' in dash and 'Vitals:' not in dash)
    check('each case has a next-step line', 'function caseNextStep(' in dash and 'Ready to validate' in dash
          and 'Consult first:' in dash and 'New intake: review the record' in dash)
    check('the latest three Phase 1 notes stay in view, earlier ones fold away',
          'function caseNotes(' in dash and 'lines.slice(-3)' in dash and 'class="case-older"' in dash
          and 'escapeHtml' in dash[dash.index('function caseNotes('):dash.index('function caseNotes(') + 700])
    q = counselor.get('/api/triage_list').get_json()['clients']
    check('the queue data still carries the fields the cards read',
          q and all(k in q[0] for k in ('can_validate', 'needs_consultation', 'owns_case', 'triage_counselor_id',
                                         'triage_validated_at', 'triage_pre_vital_priority')), q[:1])
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
