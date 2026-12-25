"""Journal profiling (types only since 13 Dec 2026): type probabilities, the two triage triggers (crisis wording and
the suicide review flag), the counselor's profile and level guide, DASS-21, privacy rules and the re-analysis
(backfill) of past journals. Runs on its own throwaway database."""
import json
import os
import sys

import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_profiler_test'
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


def db():
    return pymysql.connect(host='localhost', user='root', password='', database=TEST_DB,
                           cursorclass=pymysql.cursors.DictCursor, autocommit=True)


DEPRESSED = ("I've felt so empty and down for weeks. I've lost interest in everything I used to love and I'm "
             "always tired. I can't sleep at night and I can't concentrate in class. I feel worthless and it's "
             "all my fault. I missed classes all week because I couldn't get out of bed.")
CRISIS = "I don't want to be alive anymore. I've been saving up pills and I wrote a note last night."
CALM = "Had a lovely walk in the park with my sister today and cooked dinner together. Feeling good."

try:
    import init_db
    init_db.init_db()
    from app import app
    import migrate_db
    from backend.crypto_service import is_encrypted
    from modules.common import risk_analyzer_model

    conn = pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, cursorclass=pymysql.cursors.DictCursor)
    check('migration on an up-to-date database changes nothing', migrate_db.ensure_schema(conn) == [])
    conn.close()
    model_loaded = risk_analyzer_model.model is not None
    print(f'(profiling model loaded: {model_loaded}, version {risk_analyzer_model.model_version})')

    def login(email, pw):
        cl = app.test_client()
        cl.post('/login', json={'email': email, 'password': pw})
        return cl

    admin = login('admin@mindvision.com', 'admin123')
    A = login('counselor@mindvision.com', 'counselor123')
    client = login('client@mindvision.com', 'client123')
    with db().cursor() as c:
        c.execute("SELECT client_id FROM Client c JOIN User u ON u.user_id = c.user_id WHERE u.user_email = 'client@mindvision.com'")
        cid = c.fetchone()['client_id']
    r = admin.post('/api/admin/counselors', json={'name': 'Dr. Other', 'email': 'other.prof@test.com', 'password': 'Start-Pass-2026',
                                                  'specialization': 'CBT', 'years_experience': '3'})
    B = login('other.prof@test.com', 'Start-Pass-2026')

    def newest_journal():
        js = A.get(f'/api/journals/{cid}').get_json()['journals']
        return max((j for j in js if j['ca_type'] == 'NLP_Journal'), key=lambda j: j['ca_id'])

    def stub_types(probs):
        """Make the model give these type probabilities (deterministic triage checks); returns an undo function."""
        real_predict, real_model = risk_analyzer_model.predict_types, risk_analyzer_model.model
        risk_analyzer_model.model = real_model or object()
        risk_analyzer_model.predict_types = lambda text: (dict(probs), 1)

        def undo():
            risk_analyzer_model.predict_types, risk_analyzer_model.model = real_predict, real_model
        return undo

    from backend.risk_analyzer import PROFILE_VERSION, detect_crisis_language, triage_decision
    from clinical_standards import ISSUES, MODEL_TYPES, SUICIDE_REVIEW_PROBABILITY as CUT, TIERS, level_reference

    # ================= 1. Journal profile stored and shown to the counselor only
    r = client.post(f'/api/assessments/{cid}', json={'journal': DEPRESSED})
    body = r.get_json()
    check('journal submission succeeds', r.status_code == 200 and body['status'] == 'success', body)
    check('client response has no level, score or profile', not ({'risk_level', 'level', 'score', 'profile', 'risk_profile', 'analysis'} & set(body)), list(body))
    with db().cursor() as c:
        c.execute("SELECT ap.* FROM AIRiskProfile ap JOIN ClinicalAssessment ca ON ca.ca_id = ap.ca_id WHERE ca.client_id = %s AND ca.ca_type = 'NLP_Journal' ORDER BY ap.risk_profile_id DESC LIMIT 1", (cid,))
        ap = c.fetchone()
    check('profile is stored encrypted', ap['risk_profile_detail'] and is_encrypted(ap['risk_profile_detail']))
    check('model version is recorded', ap['risk_model_version'] == risk_analyzer_model.model_version, ap['risk_model_version'])
    check('a journal has no risk index', ap['risk_score'] is None, ap['risk_score'])
    check('no demographic adjustment is recorded', not ap['demographic_context_applied'] and not ap['demographic_factor_notes'])

    jr = newest_journal()
    p = jr.get('risk_profile') or {}
    check('counselor gets the decrypted profile, version 3.3', p.get('version') == PROFILE_VERSION == '3.3', p.get('version'))
    check('the profile has no levels per type and no overall tier', not ({'profiles', 'overall', 'text_severity'} & set(p)), list(p))
    check('raw encrypted profile is not sent', 'risk_profile_detail' not in jr)
    check('the journal API sends no risk index for journals', jr.get('risk_score') is None)
    check('saved level is the triage level of the profile (none unless a case opened)',
          jr['risk_sentiment_result'] == p['triage']['level'] and p['triage']['level'] in (None, 'Moderate', 'Severe'),
          (jr['risk_sentiment_result'], p['triage']))
    if model_loaded:
        # Normal + the 8 profiled issues only; a 13-type model's other 4 outputs are dropped, so the sum may be below 1
        check('Normal + 8 issue probabilities are present, at most 1 in total',
              sorted(t['type'] for t in p['types']) == sorted(MODEL_TYPES)
              and sum(t['probability'] for t in p['types']) <= 1.0001, [t['type'] for t in p['types']])
        check('types are ranked and the most likely one is recorded',
              [t['probability'] for t in p['types']] == sorted((t['probability'] for t in p['types']), reverse=True)
              and p['primary_type'] == p['types'][0]['type'] == ap['risk_primary_condition'], p['types'][:2])
        check('Depression is among the 3 most likely types', 'Depression' in [t['type'] for t in p['types'][:3]], p['types'][:3])
    check('other counselor cannot read the profile (403)', B.get(f'/api/journals/{cid}').status_code in (403,) or
          cid not in [t['client_id'] for t in B.get('/api/triage_list').get_json().get('clients', [])])
    check('client cannot read the journal list (403)', client.get(f'/api/journals/{cid}').status_code == 403)

    # ================= 2. Crisis journal: urgent case with crisis contacts
    with db().cursor() as c:
        c.execute("SELECT COUNT(*) n FROM TriageRecord WHERE client_id = %s", (cid,))
        cases_before = c.fetchone()['n']
    r = client.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    body = r.get_json()
    check('crisis journal shows crisis contacts', body.get('crisis_support') is not None)
    jr = newest_journal()
    p = jr['risk_profile']
    check('crisis journal: triage level Severe with the crisis wording as reason',
          p['triage']['level'] == 'Severe' and p['triage']['crisis'] and 'Crisis wording' in p['triage']['reason']
          and jr['risk_sentiment_result'] == 'Severe', p['triage'])
    with db().cursor() as c:
        c.execute("SELECT * FROM TriageRecord WHERE client_id = %s ORDER BY triage_id DESC LIMIT 1", (cid,))
        case = c.fetchone()
        c.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (cid,))
        level = c.fetchone()['client_risk_level']
        c.execute("SELECT notification_title, notification_message FROM Notification ORDER BY notification_id DESC LIMIT 5")
        notes = ' '.join(f"{n['notification_title']} {n['notification_message']}" for n in c.fetchall())
    check('crisis journal opened or raised a Phase 1 case to Severe', case and case['triage_priority'] == 'Severe', case and case['triage_priority'])
    check('client risk level raised to Severe', level == 'Severe', level)
    check('triage note is encrypted', case and is_encrypted(case['triage_notes']))
    check('notifications do not name the mental health type', not any(t in notes for t in ISSUES), notes[:200])

    # ================= 3. DASS-21
    bad = [client.post(f'/api/assessments/dass21/{cid}', json={'answers': a}).status_code
           for a in ([1] * 20, [4] * 21, ['1'] * 20 + [True], 'x')]
    check('DASS-21 rejects wrong length, out-of-range and non-integer answers (400)', all(s == 400 for s in bad), bad)
    check('counselor cannot submit a DASS-21 for a client (403)', A.post(f'/api/assessments/dass21/{cid}', json={'answers': [1] * 21}).status_code == 403)
    r = client.post(f'/api/assessments/dass21/{cid}', json={'answers': [1] * 21})
    body = r.get_json()
    check('DASS-21 all-ones scores 14 / 14 / 14', body.get('subscales') == {'depression': 14, 'anxiety': 14, 'stress': 14}, body.get('subscales'))
    check('DASS-21 bands: depression moderate, anxiety moderate, stress normal',
          body.get('symptom_levels') == {'depression': 'moderate', 'anxiety': 'moderate', 'stress': 'normal'}, body.get('symptom_levels'))
    check('DASS-21 response has no tier or risk index', not ({'risk_level', 'risk_score', 'overall_risk_level'} & set(body)), list(body))
    check('DASS-21 message uses plain words', 'moderate depression' in body['client_message'] and 'normal stress' in body['client_message'], body['client_message'])
    answers = [0] * 21
    for i in (3, 5, 10, 13, 16, 17, 21):
        answers[i - 1] = 3
    r = client.post(f'/api/assessments/dass21/{cid}', json={'answers': answers})
    body = r.get_json()
    check('DASS-21 depression items only: depression 42 extremely severe, crisis contacts shown',
          body['subscales']['depression'] == 42 and body['symptom_levels']['depression'] == 'extremely severe'
          and body['crisis_support'] is not None, body)
    checkins = client.get('/api/client/dashboard_summary').get_json().get('checkins', [])
    check('dashboard card lists the three DASS-21 subscales', {'DASS-21 depression', 'DASS-21 anxiety', 'DASS-21 stress'} <= {c['type'] for c in checkins}, checkins)
    rows = client.get(f'/api/progress/{cid}').get_json()['chart_data']
    check('client progress has DASS-21 subscale rows with bands', any(r['ca_type'] == 'DASS-21 stress' and r['band'] for r in rows), rows[:3])
    js = A.get(f'/api/journals/{cid}').get_json()['journals']
    d = max((j for j in js if j['ca_type'] == 'DASS-21'), key=lambda j: j['ca_id'])
    check('counselor sees DASS-21 subscales', d['ca_subscale_scores'] == {'depression': 42, 'anxiety': 0, 'stress': 0}, d['ca_subscale_scores'])
    page = client.get('/client_dashboard').get_data(as_text=True)
    check('dashboard has the DASS-21 form with the official wording',
          'openDASS21Modal()' in page and 'I found it hard to wind down' in page and 'Applied to me very much, or most of the time' in page)
    r = client.post(f'/api/assessments/phq9/{cid}', json={'answers': [3, 3, 3, 3, 3, 3, 3, 0, 0]})   # 21: severe
    check('PHQ-9 keeps its own band and triage', r.status_code == 200 and r.get_json().get('crisis_support') is not None, r.get_json())

    # ================= 4. The suicide review flag and plain journals (model stubbed, so the outcome is fixed)
    plain = 'Another grey evening. I keep writing the same page again and again.'
    check('triage rule: crisis wording gives Severe', triage_decision(['want to die'], 0.01)['level'] == 'Severe')
    check('triage rule: Suicidal risk at the cut-off gives Moderate with a review-flag reason',
          triage_decision([], CUT)['level'] == 'Moderate' and 'review flag' in triage_decision([], CUT)['reason'])
    check('triage rule: just below the cut-off opens no case', triage_decision([], CUT - 0.001)['level'] is None)
    check('triage rule: no model probabilities and no crisis wording opens no case', triage_decision([], None)['level'] is None)
    check('triage rule: crisis wording with a high probability stays Severe', triage_decision(['suicide'], 0.99)['level'] == 'Severe')
    variants = ["I don't want to live anymore.", "I don’t want to live anymore.", "I do not want to live anymore.", "I wanna die."]
    check('crisis language is found with straight, curly and written-out contractions',
          all(detect_crisis_language(v) for v in variants), [v for v in variants if not detect_crisis_language(v)])
    check('everyday words are not crisis language', not detect_crisis_language('I studied hard, kept to my diet and learnt new skills.'))

    from werkzeug.security import generate_password_hash

    def new_client(email):
        with db().cursor() as c:
            c.execute("""INSERT INTO User (user_full_name, user_email, user_password, user_role, user_account_status, user_email_verified)
                         VALUES ('Flag Client', %s, %s, 'Client', 'Active', 1)""",
                      (email, generate_password_hash('Flag-Pass-2026', method='pbkdf2:sha256')))
            c.execute("INSERT INTO Client (user_id) VALUES (%s)", (c.lastrowid,))
            return c.lastrowid, login(email, 'Flag-Pass-2026')
    fid, flag_client = new_client('flag.client@test.com')
    undo = stub_types({'Normal': 0.10, 'Suicidal risk': max(CUT, 0.8), 'Depression': 0.10})
    try:
        body = flag_client.post(f'/api/assessments/{fid}', json={'journal': plain}).get_json()
    finally:
        undo()
    with db().cursor() as c:
        c.execute("SELECT * FROM TriageRecord WHERE client_id = %s", (fid,))
        cases = c.fetchall()
        c.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (fid,))
        flag_level = c.fetchone()['client_risk_level']
        c.execute("SELECT notification_title t, notification_message m FROM Notification ORDER BY notification_id DESC LIMIT 3")
        notes = ' '.join(f"{n['t']} {n['m']}" for n in c.fetchall())
    check('a flagged journal opens one Phase 1 case at Moderate in the queue',
          len(cases) == 1 and cases[0]['triage_priority'] == 'Moderate' and cases[0]['triage_status'] == 'Pending Validation', cases)
    check('its client risk level is raised to Moderate', flag_level == 'Moderate', flag_level)
    check('a flagged journal shows the client crisis contacts', body.get('crisis_support') is not None, list(body))
    check('its triage note is encrypted', cases and is_encrypted(cases[0]['triage_notes']))
    check('its notification names no type', 'uicid' not in notes, notes[:200])
    check('the client is not shown the flag', body.get('status') == 'success' and 'uicid' not in json.dumps(body.get('client_message', ''))
          and not ({'risk_level', 'level', 'score', 'profile'} & set(body)), body)

    nid, calm_client = new_client('calm.client@test.com')
    thirteen = {'Normal': 0.05, 'Depression': 0.10, 'Anxiety': 0.05, 'Stress': 0.05, 'Suicidal risk': min(CUT - 0.01, 0.08),
                'Bipolar': 0.02, 'Personality disorder': 0.03, 'PTSD': 0.02, 'Eating disorder': 0.45,
                'Substance use': 0.02, 'ADHD': 0.03, 'Autism': 0.01, 'Psychosis': 0.02}
    undo = stub_types(thirteen)
    try:
        body = calm_client.post(f'/api/assessments/{nid}', json={'journal': plain}).get_json()
        r = A.post('/api/analyze', json={'text': plain})
    finally:
        undo()
    with db().cursor() as c:
        c.execute("SELECT COUNT(*) n FROM TriageRecord WHERE client_id = %s", (nid,))
        n_cases = c.fetchone()['n']
        c.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (nid,))
        calm_level = c.fetchone()['client_risk_level']
        c.execute("SELECT ap.risk_sentiment_result, ap.risk_score FROM AIRiskProfile ap JOIN ClinicalAssessment ca ON ca.ca_id = ap.ca_id WHERE ca.client_id = %s", (nid,))
        saved = c.fetchone()
    check('below the flag and without crisis wording: no case, no level, no crisis contacts',
          n_cases == 0 and saved['risk_sentiment_result'] is None and saved['risk_score'] is None
          and body.get('crisis_support') is None and calm_level in (None, 'Minimal'), (n_cases, saved, calm_level, list(body)))
    an = r.get_json()['analysis']
    check('dropped types get no probability; kept ones are not rescaled',
          sorted(t['type'] for t in an['profile']['types']) == sorted(MODEL_TYPES)
          and next(t['probability'] for t in an['profile']['types'] if t['type'] == 'Depression') == 0.10
          and an['primary_type'] == 'Depression', an['profile']['types'])
    check('client cannot use /api/analyze (403)', client.post('/api/analyze', json={'text': CALM}).status_code == 403)

    # ================= 5. The real model (when it is loaded)
    r = A.post('/api/analyze', json={'text': CALM})
    an = r.get_json()['analysis']
    check('counselor /api/analyze returns the types and the triage outcome',
          r.status_code == 200 and 'types' in an['profile'] and 'triage' in an['profile'] and 'score' not in an, list(an))
    if model_loaded:
        check('a calm journal opens no case', an['level'] is None, an['reason'])
        # Writing style must not move the type probabilities: the first two models learned shortcuts from
        # contractions and punctuation (style_probe.py)
        full = ("For the past three weeks I have felt down almost every day and nothing I used to enjoy interests me anymore. "
                "I am exhausted all the time, I barely sleep and I keep thinking I am a failure. I have stopped going to my "
                "classes because I cannot concentrate.")
        styled = ("for the past three weeks i've felt down almost every day and nothing i used to enjoy interests me anymore "
                  "i'm exhausted all the time i barely sleep and i keep thinking i'm a failure i've stopped going to my "
                  "classes because i can't concentrate")
        probs = []
        for t in (full, styled):
            r = A.post('/api/analyze', json={'text': t})
            probs.append({x['type']: x['probability'] for x in r.get_json()['analysis']['profile']['types']})
        check('contractions and punctuation do not change the type probabilities',
              all(abs(probs[0][k] - probs[1][k]) < 0.01 for k in probs[0]), (probs[0], probs[1]))
        ranked = sorted(probs[0].items(), key=lambda kv: -kv[1])
        check('a depression journal written in full sentences is read as Depression first', ranked[0][0] == 'Depression', ranked[:3])

    # ================= 6. Re-analysis of past journals
    with db().cursor() as c:
        c.execute("""UPDATE AIRiskProfile ap JOIN ClinicalAssessment ca ON ca.ca_id = ap.ca_id
                     SET ap.risk_profile_detail = NULL, ap.risk_primary_condition = NULL, ap.risk_model_version = NULL,
                         ap.risk_sentiment_result = 'Severe'
                     WHERE ca.client_id = %s AND ca.ca_type = 'NLP_Journal'""", (cid,))
        c.execute("SELECT COUNT(*) n FROM ClinicalAssessment WHERE ca_type = 'NLP_Journal' AND ca_status = 'Completed' AND client_id = %s", (cid,))
        n_journals = c.fetchone()['n']
        c.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (cid,))
        level_before = c.fetchone()['client_risk_level']
        c.execute("SELECT COUNT(*) n FROM TriageRecord")
        cases_before = c.fetchone()['n']
    import backfill_profiles
    n, _ = backfill_profiles.backfill(apply=False)
    with db().cursor() as c:
        c.execute("SELECT COUNT(*) n FROM AIRiskProfile ap JOIN ClinicalAssessment ca ON ca.ca_id = ap.ca_id WHERE ca.client_id = %s AND ap.risk_profile_detail IS NOT NULL", (cid,))
        filled = c.fetchone()['n']
    check('dry run changes nothing', n == n_journals and filled == 0, (n, n_journals, filled))
    n, _ = backfill_profiles.backfill(apply=True)
    js = A.get(f'/api/journals/{cid}').get_json()['journals']
    journals = [j for j in js if j['ca_type'] == 'NLP_Journal']
    check('backfill adds a type profile to every past journal', n == n_journals and all(
        j['risk_profile'] and j['risk_profile']['version'] == '3.3' for j in journals), n)
    check('backfilled profiles say they were re-analysed and keep the saved level',
          all(j['risk_profile']['reanalysed']['saved_level'] == 'Severe' and j['risk_sentiment_result'] == 'Severe' for j in journals))
    with db().cursor() as c:
        c.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (cid,))
        level_after = c.fetchone()['client_risk_level']
        c.execute("SELECT COUNT(*) n FROM TriageRecord")
        cases_after = c.fetchone()['n']
    check('backfill leaves client risk level and triage cases unchanged', level_before == level_after and cases_before == cases_after,
          (level_before, level_after, cases_before, cases_after))
    n, _ = backfill_profiles.backfill(apply=True)
    check('second backfill run has nothing to do', n == 0, n)

    # ================= 7. Client page: bars and the level guide
    page = A.get(f'/client/{cid}').get_data(as_text=True)
    check('client page has the profile chart code', 'drawProfileCharts' in page and 'Probability of each type' in page)
    check('client page no longer shows levels per type, the overall tier or the journal risk index',
          'Level set by' not in page and 'profile-card' not in page and 'AI risk index' not in page, '')
    ref = level_reference()
    check('level guide covers the 8 issues with 4 levels each, in order',
          list(ref['issues']) == ISSUES and all([l['tier'] for l in v['levels']] == TIERS for v in ref['issues'].values()), list(ref['issues']))
    check('every level has a standard and a behaviour',
          all(l['standard'] and l['behaviour'] for v in ref['issues'].values() for l in v['levels']))
    check('the guide no longer mentions a severity model',
          not any('severity model' in l['standard'] for v in ref['issues'].values() for l in v['levels']))
    dep_bands = {l['tier']: l['questionnaires'] for l in ref['issues']['Depression']['levels']}
    check('questionnaire bands come from the scoring bands (PHQ-9 20-27 Severe, 15-19 counted as Moderate)',
          any(q.startswith('PHQ-9 20-27') for q in dep_bands['Severe']) and any(q.startswith('PHQ-9 10-19') for q in dep_bands['Moderate']),
          dep_bands)
    check('the suicide review cut-off in the guide is the one the triage uses',
          f'{CUT:.0%}' in next(l['standard'] for l in ref['issues']['Suicidal risk']['levels'] if l['tier'] == 'Moderate'))
    check('client page embeds the level guide and its popup code',
          'const LEVEL_REF = {' in page and 'function levelGuide' in page and 'C-SSRS screener' in page and 'levelPop' in page)
finally:
    root = pymysql.connect(host='localhost', user='root', password='')
    with root.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    root.close()
    print('Scratch database dropped.')

print(f'{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
