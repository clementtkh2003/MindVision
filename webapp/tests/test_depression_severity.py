"""Depression severity on the journal's type chart (19 Dec 2026): run 6's reading is added to a journal's profile only
when Depression is the most likely type, is shown to counselors (never clients) and never changes triage: crisis
wording and the suicide review flag still decide alone. Runs on its own throwaway database."""
import os
import sys

import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_severity_test'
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


def check(name, cond, detail=''):
    results.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))


DEPRESSED = ("For the past few weeks I have felt empty almost every day. I stopped going to class, I sleep until the "
             "afternoon and I still feel tired. Nothing I used to enjoy matters anymore and I keep thinking I have let "
             "my family down.")
ANXIOUS = ("My heart races before every presentation and I cannot stop worrying about what could go wrong. I feel "
           "restless and on edge all the time and I barely sleep.")
LEVELS = ['Minimal', 'Mild', 'Moderate', 'Severe']

try:
    import init_db
    init_db.init_db()
    from app import app
    from modules.common import risk_analyzer_model as ra
    from backend import risk_analyzer as mod

    check('the type model and the severity model both load', ra.model is not None and ra.severity is not None)
    check('the severity model is run 6 as deployed (v2.1, 128 tokens)',
          ra.severity.version == '2.1' and ra.severity.max_len == 128, (ra.severity.version, ra.severity.max_len))

    # ================= 1. Analyzer
    r = ra.analyze_journal(DEPRESSED)
    s = r['severity']
    check('a Depression journal gets a severity', r['primary_type'] == 'Depression' and s is not None, r['primary_type'])
    check('severity has a level, four probabilities summing to 1 and a note',
          s and s['level'] in LEVELS and list(s['probabilities']) == LEVELS
          and abs(sum(s['probabilities'].values()) - 1) < 1e-3 and s['note'], s)
    check('the level is the most likely of the four', s and s['level'] == max(s['probabilities'], key=s['probabilities'].get))
    check('the profile stores the same severity, version 3.3',
          r['profile']['severity'] == s and r['profile']['version'] == mod.PROFILE_VERSION == '3.3')
    check('this journal opens no case (severity does not open one)', r['level'] is None and not r['opens_case'], r['level'])
    r2 = ra.analyze_journal(ANXIOUS)
    check('a journal whose most likely type is not Depression gets no severity',
          r2['primary_type'] != 'Depression' and r2['severity'] is None and r2['profile']['severity'] is None, r2['primary_type'])
    r3 = ra.analyze_journal('')
    check('an empty journal gets no severity', r3['severity'] is None)

    # ================= 2. Triage ignores the severity entirely
    real_predict, real_read = ra.predict_types, ra.severity.read
    try:
        ra.severity.read = lambda text: {'level': 'Severe', 'probabilities': {'Minimal': 0.0, 'Mild': 0.0, 'Moderate': 0.0, 'Severe': 1.0}, 'windows': 1}
        ra.predict_types = lambda text: ({'Depression': 0.9, 'Suicidal risk': 0.01, 'Normal': 0.09}, 1)
        r = ra.analyze_journal('I feel low.')
        check('a Severe severity with no crisis wording and no flag opens no case',
              r['severity']['level'] == 'Severe' and r['level'] is None and not r['opens_case'], r['level'])
        ra.severity.read = lambda text: {'level': 'Minimal', 'probabilities': {'Minimal': 1.0, 'Mild': 0.0, 'Moderate': 0.0, 'Severe': 0.0}, 'windows': 1}
        r = ra.analyze_journal('I want to kill myself.')
        check('crisis wording still gives Severe when the severity says Minimal',
              r['severity']['level'] == 'Minimal' and r['level'] == 'Severe', r['level'])
        ra.predict_types = lambda text: ({'Depression': 0.6, 'Suicidal risk': 0.35, 'Normal': 0.05}, 1)
        r = ra.analyze_journal('I feel low.')
        check('the suicide review flag still gives Moderate when the severity says Minimal',
              r['severity']['level'] == 'Minimal' and r['level'] == 'Moderate', r['level'])
        ra.predict_types = lambda text: ({'Anxiety': 0.9, 'Depression': 0.05, 'Normal': 0.05}, 1)
        called = []
        ra.severity.read = lambda text: called.append(1) or {}
        r = ra.analyze_journal('I worry all the time.')
        check('the severity model is not run when Depression is not the most likely type', not called and r['severity'] is None)
    finally:
        ra.predict_types, ra.severity.read = real_predict, real_read
    saved = ra.severity
    try:
        ra.severity = None
        r = ra.analyze_journal(DEPRESSED)
        check('without the severity folder a journal is profiled as before, with no severity',
              r['severity'] is None and r['primary_type'] == 'Depression' and r['profile']['types'])
    finally:
        ra.severity = saved

    # ================= 3. Through the app: stored, counselor sees it, client does not
    def login(email, pw):
        cl = app.test_client()
        cl.post('/login', json={'email': email, 'password': pw})
        return cl

    counselor = login('counselor@mindvision.com', 'counselor123')
    client = login('client@mindvision.com', 'client123')
    db = pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, cursorclass=pymysql.cursors.DictCursor, autocommit=True)
    with db.cursor() as c:
        c.execute("SELECT client_id FROM Client c JOIN User u ON u.user_id = c.user_id WHERE u.user_email = 'client@mindvision.com'")
        cid = c.fetchone()['client_id']
        c.execute("SELECT COUNT(*) n FROM TriageRecord WHERE client_id = %s", (cid,))
        cases_before = c.fetchone()['n']
    resp = client.post(f'/api/assessments/{cid}', json={'journal': DEPRESSED})
    body = resp.get_json()
    check('the client submits the journal', resp.status_code == 200 and body['status'] == 'success', body)
    check('the client response carries no severity or profile', not ({'severity', 'profile', 'risk_profile', 'analysis'} & set(body)), list(body))
    with db.cursor() as c:
        c.execute("SELECT COUNT(*) n FROM TriageRecord WHERE client_id = %s", (cid,))
        check('no triage case is opened by the severity', c.fetchone()['n'] == cases_before)
    js = counselor.get(f'/api/journals/{cid}').get_json()['journals']
    j = max((x for x in js if x['ca_type'] == 'NLP_Journal'), key=lambda x: x['ca_id'])
    sev = (j.get('risk_profile') or {}).get('severity')
    check('the counselor gets the depression severity with the journal', sev and sev['level'] in LEVELS and sev['scale'] == 'depression', sev)
    check('the stored journal level stays empty (no case)', j['risk_sentiment_result'] is None, j['risk_sentiment_result'])
    cj = client.get(f'/api/journals/{cid}').get_json()
    own = [x for x in (cj or {}).get('journals', []) if x.get('ca_type') == 'NLP_Journal']
    check('the client never gets the profile or severity of their journals', all(not x.get('risk_profile') for x in own))
    a = counselor.post('/api/analyze', json={'text': DEPRESSED}).get_json()
    check('the counselor analyse endpoint returns the severity too', a and a['analysis']['severity'] and a['analysis']['severity']['level'] in LEVELS)
    page = counselor.get(f'/client/{cid}')
    html = page.get_data(as_text=True)
    check('the client record page has the severity strip code', page.status_code == 200 and 'function severityStrip' in html and 'Depression severity (run 6 model)' in html)
    db.close()
except Exception as e:
    import traceback
    traceback.print_exc()
    check('suite ran without an error', False, e)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()

print(f'\n{sum(results)}/{len(results)} passed')
sys.exit(0 if all(results) else 1)
