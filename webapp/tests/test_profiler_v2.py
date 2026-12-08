"""Profiling model v2: type probabilities, standards-based severity per type, counselor profile,
DASS-21 questionnaire, privacy rules and the re-analysis (backfill) of past journals.
Runs on its own throwaway database."""
import json
import os
import sys

import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_profiler_test'
os.environ['DB_NAME'] = TEST_DB
os.environ['MV_SKIP_EMAIL_VERIFICATION'] = '1'
WEBAPP = r'D:\Project Development\MindVision\webapp'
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

    # ================= 1. Journal profile stored and shown to the counselor only
    r = client.post(f'/api/assessments/{cid}', json={'journal': DEPRESSED})
    body = r.get_json()
    check('journal submission succeeds', r.status_code == 200 and body['status'] == 'success', body)
    check('client response has no tier, score or profile', not ({'risk_level', 'level', 'score', 'profile', 'risk_profile', 'analysis'} & set(body)), list(body))
    with db().cursor() as c:
        c.execute("SELECT ap.* FROM AIRiskProfile ap JOIN ClinicalAssessment ca ON ca.ca_id = ap.ca_id WHERE ca.client_id = %s AND ca.ca_type = 'NLP_Journal' ORDER BY ap.risk_profile_id DESC LIMIT 1", (cid,))
        ap = c.fetchone()
    check('profile is stored encrypted', ap['risk_profile_detail'] and is_encrypted(ap['risk_profile_detail']))
    check('model version is recorded', ap['risk_model_version'] == risk_analyzer_model.model_version, ap['risk_model_version'])
    check('primary type is recorded', bool(ap['risk_primary_condition']), ap['risk_primary_condition'])

    js = A.get(f'/api/journals/{cid}').get_json()['journals']
    jr = next(j for j in js if j['ca_type'] == 'NLP_Journal')
    p = jr.get('risk_profile') or {}
    check('counselor gets the decrypted profile', bool(p.get('profiles')), list(p))
    check('raw encrypted profile is not sent', 'risk_profile_detail' not in jr)
    dep = next((x for x in p.get('profiles', []) if x['type'] == 'Depression'), None)
    check('depression is profiled with ICD-10 count and reasons', dep and 'ICD-10' in dep['standard'] and dep['reasons'], dep)
    check('depression level is Moderate or higher with daily-life impact', dep and dep['tier'] in ('Moderate', 'Severe'), dep and dep['tier'])
    check('evidence quotes come from the journal', dep and all(e['quote'].rstrip('…')[:20] in DEPRESSED for e in dep['evidence']))
    check('overall tier matches the saved level', p['overall']['tier'] == jr['risk_sentiment_result'], (p['overall'], jr['risk_sentiment_result']))
    if model_loaded:
        # Normal + the 8 profiled issues only; a 13-type model's other 4 outputs are dropped, so the sum may be below 1
        from clinical_standards import MODEL_TYPES
        check('Normal + 8 issue probabilities are present, at most 1 in total',
              sorted(t['type'] for t in p['types']) == sorted(MODEL_TYPES)
              and sum(t['probability'] for t in p['types']) <= 1.0001, [t['type'] for t in p['types']])
        check('profiles name only the 8 issues', all(x['type'] in MODEL_TYPES[1:] for x in p['profiles']),
              [x['type'] for x in p['profiles']])
        check('Depression is among the 3 most likely types', 'Depression' in [t['type'] for t in p['types'][:3]], p['types'][:3])
    check('Moderate journal opened a Phase 1 case', jr['risk_sentiment_result'] in ('Moderate', 'Severe'))

    check('other counselor cannot read the profile (403)', B.get(f'/api/journals/{cid}').status_code in (403,) or
          cid not in [t['client_id'] for t in B.get('/api/triage_list').get_json().get('clients', [])])
    check('client cannot read the journal list (403)', client.get(f'/api/journals/{cid}').status_code == 403)
    with db().cursor() as c:
        c.execute("SELECT notification_title, notification_message FROM Notification ORDER BY notification_id DESC LIMIT 5")
        notes = ' '.join(f"{n['notification_title']} {n['notification_message']}" for n in c.fetchall())
    check('notifications do not name the mental health type', not any(t in notes for t in ('Depression', 'Anxiety', 'PTSD', 'Bipolar')), notes[:200])
    with db().cursor() as c:
        c.execute("SELECT triage_notes FROM TriageRecord WHERE client_id = %s ORDER BY triage_id DESC LIMIT 1", (cid,))
        tn = c.fetchone()['triage_notes']
    check('triage note with the type is encrypted', is_encrypted(tn))

    # ================= 2. Crisis journal
    r = client.post(f'/api/assessments/{cid}', json={'journal': CRISIS})
    body = r.get_json()
    check('crisis journal shows crisis contacts', body.get('crisis_support') is not None)
    p = newest_journal()['risk_profile']
    sr = next((x for x in p['profiles'] if x['type'] == 'Suicidal risk'), None)
    check('crisis journal: Suicidal risk Severe, C-SSRS High', sr and sr['tier'] == 'Severe' and sr.get('cssrs_level') == 'High', sr)
    check('crisis journal: overall Severe set by Suicidal risk', p['overall']['tier'] == 'Severe' and p['overall']['deciding_type'] == 'Suicidal risk', p['overall'])
    check('NICE NG225 reminder in the reasons', any('NICE NG225' in r for r in sr['reasons']))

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

    # ================= 4. Recent questionnaires feed the journal profile
    client.post(f'/api/assessments/phq9/{cid}', json={'answers': [3, 3, 3, 3, 3, 3, 3, 0, 0]})   # 21: severe
    client.post(f'/api/assessments/{cid}', json={'journal': DEPRESSED})
    p = newest_journal()['risk_profile']
    dep = next((x for x in p['profiles'] if x['type'] == 'Depression'), {'tier': None, 'questionnaires': []})
    check('recent PHQ-9 band appears and raises depression to Severe',
          dep['tier'] == 'Severe' and any(q['scale'] == 'PHQ-9' and q['band'] == 'Severe' for q in dep['questionnaires']), dep)
    check('recent DASS-21 depression band also listed', any(q['scale'] == 'DASS-21 depression' for q in dep['questionnaires']))

    # ================= 5. Calm journal and the analyze endpoint
    client.post(f'/api/assessments/{cid}', json={'journal': CALM})
    p = newest_journal()['risk_profile']
    risky = [x for x in p['profiles'] if x['tier'] in ('Moderate', 'Severe') and not x['questionnaires']]
    check('calm journal has no Moderate/Severe type from its own text', not risky, risky)
    check('client cannot use /api/analyze (403)', client.post('/api/analyze', json={'text': CALM}).status_code == 403)
    r = A.post('/api/analyze', json={'text': DEPRESSED})
    check('counselor /api/analyze returns the profile', r.status_code == 200 and r.get_json()['analysis']['profile']['profiles'], r.status_code)
    sub_text = ("I keep drinking way more than I planned. I tried to quit but I relapsed, the cravings are awful "
                "and I get the shakes without a drink.")
    r = A.post('/api/analyze', json={'text': sub_text})
    sub = next((x for x in r.get_json()['analysis']['profile']['profiles'] if x['type'] == 'Substance use'), None)
    check('substance use: 4 DSM-5-TR criteria give Moderate', sub and sub['tier'] == 'Moderate', sub and (sub['tier'], sub['reasons']))
    if model_loaded:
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
        c.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (cid,))
        level_before = c.fetchone()['client_risk_level']
        c.execute("SELECT COUNT(*) n FROM TriageRecord WHERE client_id = %s", (cid,))
        cases_before = c.fetchone()['n']
    import backfill_profiles
    n, _ = backfill_profiles.backfill(apply=False)
    with db().cursor() as c:
        c.execute("SELECT COUNT(*) n FROM AIRiskProfile WHERE risk_profile_detail IS NOT NULL AND risk_model_version IS NOT NULL")
        filled = c.fetchone()['n']
    check('dry run changes nothing', n == 4 and filled == 0, (n, filled))
    n, _ = backfill_profiles.backfill(apply=True)
    js = A.get(f'/api/journals/{cid}').get_json()['journals']
    journals = [j for j in js if j['ca_type'] == 'NLP_Journal']
    check('backfill adds a profile to every past journal', n == 4 and all(j['risk_profile'] for j in journals), n)
    check('backfilled profiles say they were re-analysed and keep the saved level',
          all(j['risk_profile']['reanalysed']['saved_level'] == 'Severe' and j['risk_sentiment_result'] == 'Severe' for j in journals))
    with db().cursor() as c:
        c.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (cid,))
        level_after = c.fetchone()['client_risk_level']
        c.execute("SELECT COUNT(*) n FROM TriageRecord WHERE client_id = %s", (cid,))
        cases_after = c.fetchone()['n']
    check('backfill leaves client risk level and triage cases unchanged', level_before == level_after and cases_before == cases_after,
          (level_before, level_after, cases_before, cases_after))
    old = next(j for j in journals if j['ca_journal'] == DEPRESSED and any(
        q['scale'] == 'PHQ-9' for x in j['risk_profile']['profiles'] for q in x['questionnaires']))
    check('backfill counts questionnaires as of the journal date', old is not None)
    n, _ = backfill_profiles.backfill(apply=True)
    check('second backfill run has nothing to do', n == 0, n)

    # ================= 7. Suicidal risk: wording variants and the model review flag
    from backend.risk_analyzer import detect_crisis_language
    from clinical_standards import SUICIDE_REVIEW_PROBABILITY as CUT, build_profile

    def suicide_tier(text):
        sr = next((x for x in build_profile(text)['profiles'] if x['type'] == 'Suicidal risk'), None)
        return sr['tier'] if sr else 'Minimal'
    variants = ["I don't want to live anymore.", "I don’t want to live anymore.", "I do not want to live anymore.",
                "I wish I wasn’t here.", "I wish I was not here.", "I wanna die."]
    tiers = {v: suicide_tier(v) for v in variants}
    check('straight, curly and written-out contractions are all Severe', set(tiers.values()) == {'Severe'}, tiers)
    check('crisis language is found with straight, curly and written-out contractions',
          all(detect_crisis_language(v) for v in variants[:3]))
    check('a curly apostrophe still counts as a negation', suicide_tier("I don’t want to die, I love my life.") == 'Minimal')
    check('"life is worth living" is not read as a wish to be dead',
          suicide_tier('My sister reminds me that life is worth living.') == 'Minimal')
    check('a curly apostrophe does not hide depression symptoms',
          [x['tier'] for x in build_profile(DEPRESSED)['profiles']] ==
          [x['tier'] for x in build_profile(DEPRESSED.replace("'", '’'))['profiles']])

    plain = 'Another grey evening. I keep writing the same page again and again.'
    def flagged(prob, text=plain):
        pr = build_profile(text, {'Suicidal risk': prob, 'Depression': 1 - prob})
        return pr, next((x for x in pr['profiles'] if x['type'] == 'Suicidal risk'), None)
    pr, sr = flagged(CUT)
    check('at the review level the journal becomes Moderate, set by Suicidal risk',
          pr['overall']['tier'] == 'Moderate' and pr['overall']['deciding_type'] == 'Suicidal risk' and sr['tier'] == 'Moderate', pr['overall'])
    check('the reason says it is a review flag and to ask directly',
          any('review flag' in x and 'Ask directly' in x for x in sr['reasons']), sr['reasons'])
    pr, sr = flagged(CUT - 0.01)
    check('just below the review level nothing is raised', not sr or sr['tier'] != 'Moderate', sr)
    _, sr = flagged(0.97, "I don't want to live anymore.")
    check('stated suicidal thoughts stay Severe, not Moderate', sr['tier'] == 'Severe', sr)
    check('no probabilities (model missing): no flag and no error', build_profile(plain)['overall']['tier'] == 'Minimal')

    # GAD-7 items 1, 2 and 6 in plain wording (all three were missed in the report's mixed depression/anxiety journal)
    from clinical_standards import ANXIETY_ITEMS, match_items, sentences
    def gad_item(key, text):
        return key in match_items(sentences(text), [i for i in ANXIETY_ITEMS if i[0] == key])
    check('GAD-7 item 1: "on edge" after another feeling ("restless and on edge") is found',
          gad_item('nervous', 'I feel restless and on edge.') and gad_item('nervous', "I'm tired and anxious."))
    check('GAD-7 item 1: a denied or absent feeling is not counted',
          not gad_item('nervous', "I don't feel tired and anxious.") and not gad_item('nervous', 'I feel calm and not anxious.'))
    worry = ["I can't stop or control the worrying.", "I cannot control my worries.", "My worrying is out of control."]
    check('GAD-7 item 2: "can\'t stop or control the worrying" and similar are found',
          all(gad_item('uncontrolled_worry', t) for t in worry), [t for t in worry if not gad_item('uncontrolled_worry', t)])
    check('GAD-7 item 2: worry the client can control is not counted',
          not any(gad_item('uncontrolled_worry', t) for t in ["I can stop worrying when I go for a walk.",
                                                              "My worrying is under control now."]))
    irritable = ["I get irritable over small things.", "I've been feeling irritable lately.", "I get annoyed by every little thing."]
    check('GAD-7 item 6: first-person irritability without "so"/"very" is found',
          all(gad_item('irritable', t) for t in irritable), [t for t in irritable if not gad_item('irritable', t)])
    not_irritable = ["I'm not irritable.", "I don't get irritable anymore.", "My boss is irritable today.",
                     "I never get annoyed by small things."]
    check('GAD-7 item 6: denied or someone else\'s irritability is not counted',
          not any(gad_item('irritable', t) for t in not_irritable), [t for t in not_irritable if gad_item('irritable', t)])
    ax = next((x for x in build_profile("I can't stop or control the worrying. I get irritable over small things.")['profiles']
               if x['type'] == 'Anxiety'), None)
    check('the two items together grade Anxiety Mild with both quoted',
          ax and ax['tier'] == 'Mild' and {'Not able to stop or control worrying', 'Easily annoyed or irritable'}
          <= {e['item'] for e in ax['evidence']}, ax)

    # 8 issues only (since 8 Dec 2026): a 13-type model's other outputs are dropped, not spread over the rest
    from clinical_standards import ISSUES, MODEL_TYPES, RULES
    check('the engine grades exactly the 8 issues', sorted(RULES) == sorted(ISSUES) and len(ISSUES) == 8, sorted(RULES))
    thirteen = {'Normal': 0.05, 'Depression': 0.10, 'Anxiety': 0.05, 'Stress': 0.05, 'Suicidal risk': 0.05,
                'Bipolar': 0.02, 'Personality disorder': 0.03, 'PTSD': 0.02, 'Eating disorder': 0.55,
                'Substance use': 0.02, 'ADHD': 0.03, 'Autism': 0.01, 'Psychosis': 0.02}
    ed = build_profile("I binge and then make myself sick three times a week. I count every calorie.", thirteen)
    check('dropped types get no probability and no profile',
          sorted(t['type'] for t in ed['types']) == sorted(MODEL_TYPES)
          and all(x['type'] in ISSUES for x in ed['profiles']) and ed['overall']['primary_type'] in MODEL_TYPES,
          (ed['types'], [x['type'] for x in ed['profiles']], ed['overall']))
    check('kept probabilities are not rescaled', next(t['probability'] for t in ed['types'] if t['type'] == 'Depression') == 0.10)

    from werkzeug.security import generate_password_hash
    with db().cursor() as c:
        c.execute("""INSERT INTO User (user_full_name, user_email, user_password, user_role, user_account_status, user_email_verified)
                     VALUES ('Flag Client', 'flag.client@test.com', %s, 'Client', 'Active', 1)""",
                  (generate_password_hash('Flag-Pass-2026', method='pbkdf2:sha256'),))
        c.execute("INSERT INTO Client (user_id) VALUES (%s)", (c.lastrowid,))
        fid = c.lastrowid
    flag_client = login('flag.client@test.com', 'Flag-Pass-2026')
    real_predict = risk_analyzer_model._predict
    real_model = risk_analyzer_model.model
    risk_analyzer_model.model = real_model or object()
    risk_analyzer_model._predict = lambda text: ({'Suicidal risk': max(CUT, 0.8), 'Depression': 1 - max(CUT, 0.8)}, {'Minimal': 1.0}, 1)
    try:
        body = flag_client.post(f'/api/assessments/{fid}', json={'journal': plain}).get_json()
    finally:
        risk_analyzer_model._predict, risk_analyzer_model.model = real_predict, real_model
    with db().cursor() as c:
        c.execute("SELECT * FROM TriageRecord WHERE client_id = %s", (fid,))
        cases = c.fetchall()
        c.execute("SELECT notification_title t, notification_message m FROM Notification ORDER BY notification_id DESC LIMIT 3")
        notes = ' '.join(f"{n['t']} {n['m']}" for n in c.fetchall())
    check('a flagged journal opens one Phase 1 case at Moderate in the queue',
          len(cases) == 1 and cases[0]['triage_priority'] == 'Moderate' and cases[0]['triage_status'] == 'Pending Validation', cases)
    check('its triage note is encrypted', cases and is_encrypted(cases[0]['triage_notes']))
    check('its notification names no type', 'uicid' not in notes, notes[:200])
    check('the client is not shown the flag', body.get('status') == 'success' and 'uicid' not in json.dumps(body.get('client_message', ''))
          and not ({'risk_level', 'level', 'score', 'profile'} & set(body)), body)

    page = A.get(f'/client/{cid}').get_data(as_text=True)
    check('client page has the profile chart code', 'drawProfileCharts' in page and 'Probability of each type' in page)

    # Level guide shown when pointing at a probability bar (design B), written from the engine's rules
    from clinical_standards import TIERS, level_reference
    ref = level_reference()
    check('level guide covers the 8 issues with 4 levels each, in order',
          list(ref['issues']) == ISSUES and all([l['tier'] for l in v['levels']] == TIERS for v in ref['issues'].values()), list(ref['issues']))
    check('every level has a standard and a behaviour',
          all(l['standard'] and l['behaviour'] for v in ref['issues'].values() for l in v['levels']))
    dep_bands = {l['tier']: l['questionnaires'] for l in ref['issues']['Depression']['levels']}
    check('questionnaire bands come from the scoring bands (PHQ-9 20-27 Severe, 15-19 counted as Moderate)',
          any(q.startswith('PHQ-9 20-27') for q in dep_bands['Severe']) and any(q.startswith('PHQ-9 10-19') for q in dep_bands['Moderate']),
          dep_bands)
    check('the suicide review cut-off in the guide is the one the engine uses',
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
