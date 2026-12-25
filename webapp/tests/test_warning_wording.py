"""Warning wording for every type (19 Dec 2026): each type's warning signs open a Moderate triage case, danger wording
(more suicide wording, harm to others, voices that give orders) a Severe one, everyday wording none; the case shows
the client crisis contacts and the counselor the reason. Runs on its own throwaway database."""
import os
import sys

import pymysql

sys.stdout.reconfigure(encoding='utf-8')
TEST_DB = 'mindvision_warning_test'
os.environ['DB_NAME'] = TEST_DB
os.environ['MV_SKIP_EMAIL_VERIFICATION'] = '1'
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


# (type, group, level, text) - one example per group, raw journal style
EXAMPLES = [
    ('Any type', 'harm to others', 'Severe', "Sometimes I want to hurt someone so badly."),
    ('Suicidal risk', 'more suicide wording', 'Severe', "Honestly I wish I was dead."),
    ('Suicidal risk', 'feeling a burden', 'Moderate', "I'm a burden to everyone around me."),
    ('Depression', 'cannot function', 'Moderate', "I can't get out of bed most mornings."),
    ('Depression', 'hopeless or worthless', 'Moderate', "I feel so hopeless about everything."),
    ('Anxiety', 'panic that does not stop', 'Moderate', "I get panic attacks every day now."),
    ('Anxiety', 'cannot leave the house', 'Moderate', "I can't leave the house without shaking."),
    ('Stress', 'cannot cope', 'Moderate', "Work and bills, I just can't cope."),
    ('Substance use', 'losing control of use', 'Moderate', "I relapsed again last weekend."),
    ('Psychosis', 'voices that give orders', 'Severe', "The voices keep telling me to hurt my sister."),
    ('Psychosis', 'hallucinations or paranoia', 'Moderate', "I keep hearing voices at night."),
    ('Bipolar', 'mania signs', 'Moderate', "I haven't slept in three days and I feel amazing."),
    ('PTSD', 'reliving the trauma', 'Moderate', "The flashbacks came back this week."),
    ('PTSD', 'abuse or assault', 'Moderate', "When I was 15 I was sexually assaulted."),
]
EVERYDAY = ["Had a calm day, went to the gym and cooked dinner with my wife.",
            "I withdrew some cash at the ATM and paid the bills.",
            "The internet blackout lasted an hour at the office.",
            "We drove 3 kms to the beach and watched the sunset.",
            "My son is starting at a new school next week."]

try:
    from warning_wording import WORDING, detect_warning_wording
    from risk_analyzer import triage_decision
    import risk_analyzer

    # ================= 1. The wording itself
    groups = {(t, g) for t, gs in WORDING.items() for g in gs}
    check('every type has wording (8 issues + any type)', {t for t, _ in groups} == {
        'Any type', 'Suicidal risk', 'Depression', 'Anxiety', 'Stress', 'Substance use', 'Psychosis', 'Bipolar', 'PTSD'})
    check('every group has an example here', groups == {(t, g) for t, g, _, _ in EXAMPLES})
    for t, g, lvl, text in EXAMPLES:
        found = detect_warning_wording(text)
        check(f'{t} / {g}: "{text}" matches at {lvl}',
              any(w['type'] == t and w['group'] == g and w['level'] == lvl for w in found), found)
    check('curly apostrophes match too', detect_warning_wording("I can\u2019t get out of bed")[0]['group'] == 'cannot function')
    check('cleaned text (contractions written out, no punctuation) matches too',
          detect_warning_wording('i have not slept in three days')[0]['type'] == 'Bipolar')
    for text in EVERYDAY:
        check(f'everyday wording opens nothing: "{text}"', detect_warning_wording(text) == [], detect_warning_wording(text))

    # ================= 2. The triage rule
    sign = [{'type': 'PTSD', 'group': 'reliving the trauma', 'level': 'Moderate', 'phrase': 'flashbacks'}]
    r = triage_decision([], 0.01, warnings=sign)
    check('a warning sign alone opens a Moderate case', r['level'] == 'Moderate' and r['opens_case'] and not r['crisis'], r)
    check('its reason names the type, group and phrase', 'PTSD, reliving the trauma ("flashbacks")' in r['reason'], r['reason'])
    r = triage_decision([], 0.50, warnings=sign)
    check('flag and warning sign together: Moderate, both reasons', r['level'] == 'Moderate' and 'review flag' in r['reason']
          and 'Warning signs' in r['reason'], r['reason'])
    r = triage_decision(['want to die'], 0.01, warnings=sign)
    check('crisis wording still wins: Severe', r['level'] == 'Severe')
    check('no wording, low probability: no case', triage_decision([], 0.01, warnings=[])['level'] is None)
    check('old calls without warnings behave as before', triage_decision([], 0.01)['level'] is None
          and triage_decision([], 0.99)['level'] == 'Moderate')

    # ================= 3. analyze_journal (model loaded)
    ra = risk_analyzer.RiskAnalyzer()
    check('model loads', ra.model is not None)
    r = ra.analyze_journal("The voices keep telling me to hurt my sister and I am scared.")
    check('voices that give orders: Severe crisis case', r['level'] == 'Severe' and r['crisis_flag']
          and 'voices keep telling me to hurt' in r['crisis_terms'], (r['level'], r['crisis_terms']))
    check('the profile stores the warning signs (version 3.3)', r['profile']['version'] == '3.3'
          and any(w['group'] == 'voices that give orders' for w in r['profile']['triage']['warning_signs']))
    r = ra.analyze_journal("I relapsed again last weekend after six months sober.")
    check('a relapse opens a Moderate case', r['level'] == 'Moderate' and not r['crisis_flag'], (r['level'], r['reason']))
    r = ra.analyze_journal(EVERYDAY[0])
    check('an everyday journal opens no case', r['level'] is None and r['warning_signs'] == [], (r['level'], r['warning_signs']))

    # ================= 4. Through the app
    import init_db
    init_db.init_db()
    from app import app

    def login(email, pw):
        cl = app.test_client()
        cl.post('/login', json={'email': email, 'password': pw})
        return cl

    counselor = login('counselor@mindvision.com', 'counselor123')
    client = login('client@mindvision.com', 'client123')
    db = pymysql.connect(host='localhost', user='root', password='', database=TEST_DB,
                         cursorclass=pymysql.cursors.DictCursor, autocommit=True)
    with db.cursor() as c:
        c.execute("SELECT client_id FROM Client c JOIN User u ON u.user_id = c.user_id WHERE u.user_email = 'client@mindvision.com'")
        cid = c.fetchone()['client_id']
    text = "The flashbacks came back this week and I barely sleep. Every loud noise puts me right back there."
    body = client.post(f'/api/assessments/{cid}', json={'journal': text}).get_json()
    check('the client gets crisis contacts for a warning-sign case', body and body['status'] == 'success'
          and body['crisis_support'], body)
    check('the client response has no reason, type or profile', not ({'reason', 'profile', 'risk_profile', 'analysis',
                                                                       'warning_signs'} & set(body)), list(body))
    js = counselor.get(f'/api/journals/{cid}').get_json()['journals']
    j = max((x for x in js if x['ca_type'] == 'NLP_Journal'), key=lambda x: x['ca_id'])
    check('the journal is stored at Moderate', j['risk_sentiment_result'] == 'Moderate', j['risk_sentiment_result'])
    t = (j.get('risk_profile') or {}).get('triage') or {}
    check('the counselor sees the warning sign and the reason', any(w['type'] == 'PTSD' for w in t.get('warning_signs', []))
          and 'Warning signs' in (t.get('reason') or ''), t)
    with db.cursor() as c:
        c.execute("SELECT triage_status, triage_pre_vital_priority FROM TriageRecord WHERE client_id = %s ORDER BY triage_id DESC LIMIT 1", (cid,))
        case = c.fetchone()
        c.execute("SELECT notification_title, notification_message FROM Notification ORDER BY notification_id DESC LIMIT 1")
        note = c.fetchone()
    check('a Phase 1 case is open for it', case and case['triage_pre_vital_priority'] in ('Moderate', 'Severe'), case)
    check('the notification carries the level only, not the type or phrase', note and 'PTSD' not in str(note)
          and 'flashback' not in str(note).lower(), note)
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

print(f'\n{sum(results)}/{len(results)} checks passed')
sys.exit(0 if all(results) else 1)
