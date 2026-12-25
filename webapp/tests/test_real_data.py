"""Checks that no invented values remain, against a throwaway database."""
import os
import sys
import json
import pymysql

TEST_DB = 'mindvision_mockcheck_test'
os.environ['DB_NAME'] = TEST_DB
WEBAPP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WEBAPP)

admin = pymysql.connect(host='localhost', user='root', password='')
with admin.cursor() as c:
    c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    c.execute(f'CREATE DATABASE {TEST_DB}')
admin.close()

results = []
def check(name, cond, detail=''):
    results.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))

try:
    import init_db
    init_db.init_db()
    db = pymysql.connect(host='localhost', user='root', password='', database=TEST_DB, cursorclass=pymysql.cursors.DictCursor)
    with db.cursor() as cur:
        cur.execute('SELECT COUNT(*) n FROM SystemIncident'); check('seed: no fabricated incidents', cur.fetchone()['n'] == 0)
        cur.execute('SELECT COUNT(*) n FROM SystemHealthLog'); check('seed: no fabricated health logs', cur.fetchone()['n'] == 0)
        cur.execute('SELECT COUNT(*) n FROM AIRiskProfile'); check('seed: no fabricated AI results', cur.fetchone()['n'] == 0)
        cur.execute('SELECT COUNT(*) n FROM Feedback'); check('seed: no fabricated feedback', cur.fetchone()['n'] == 0)
        cur.execute("SELECT COUNT(*) n FROM ResourceLibrary WHERE lib_file_path = '#'"); check('seed: no library items without a source', cur.fetchone()['n'] == 0)
        cur.execute("SELECT COUNT(*) n FROM ResourceLibrary WHERE lib_file_path LIKE '%%PMC9840507%%'"); check('seed: corrected Cuijpers 2023 link', cur.fetchone()['n'] == 1)
        cur.execute("SELECT COUNT(*) n FROM Chat WHERE chat_content NOT LIKE 'ENC::GCM::v1::%%'"); check('seed: chat encrypted', cur.fetchone()['n'] == 0)
        cur.execute("SELECT COUNT(*) n FROM ClinicalProgress WHERE cp_activity_notes NOT LIKE 'ENC::GCM::v1::%%'"); check('seed: progress notes encrypted', cur.fetchone()['n'] == 0)
    db.close()

    from app import app
    from backend.risk_analyzer import RiskAnalyzer
    # The demographic adjustment was removed with the journal risk index on 13 Dec 2026: no benchmark values remain
    check('no demographic benchmarks in the analyzer', not hasattr(RiskAnalyzer, 'DEMOGRAPHIC_BENCHMARKS'))

    def login(email, pw):
        cl = app.test_client()
        r = cl.post('/login', json={'email': email, 'password': pw})
        assert r.status_code == 200, r.get_json()
        return cl

    adm = login('admin@mindvision.com', 'admin123')
    stats = adm.get('/api/admin/uptime_stats').get_json()
    blob = json.dumps(stats)
    for fake in ['6.3 mins', '99.98%', '99.85%', '99.78%', '99.95%', '38.2ms', '16.4ms']:
        check(f'uptime stats: no hard-coded "{fake}"', fake not in blob)
    check('uptime stats: MTTR says no incidents', 'No resolved incidents' in stats['summary']['mttr'], stats['summary']['mttr'])
    check('uptime stats: unmeasured services say "Not measured"',
          sum(1 for s in stats['services'] if s['uptime'] == 'Not measured') == 5)
    check('uptime stats: probe-based uptime with basis text', stats['summary']['overall_uptime'].endswith('%') and 'health probes' in stats['summary']['uptime_basis'], stats['summary'])
    tl = stats['timeline']['uptime_percentages']
    check('timeline: hours without probes are empty, not 0 or 100', all(v is None for v in tl[:-1]) and tl[-1] is not None, tl)
    check('live probe: model status reported', stats['live_probe'].get('ai_model_loaded') is True)
    print('   summary:', stats['summary']['overall_uptime'], '|', stats['summary']['uptime_basis'], '| current:', stats['summary']['current_status'])

    logs = adm.get('/api/admin/logs').get_json()['logs']
    msgs = ' '.join(l['message'] for l in logs)
    check('activity log: no fixed "connection pool established" line', 'connection pool established' not in msgs)
    check('activity log: no "Active Triage" placeholder timestamps', all(l['timestamp'] != 'Active Triage' for l in logs))

    client = login('client@mindvision.com', 'client123')
    rec = client.get('/api/matching/recommend/1').get_json()['recommendations']
    check('matching: rule-based score with reasons, no "confidence"',
          rec and 'match_reasons' in rec[0] and 'match_confidence' not in rec[0] and 0 <= rec[0]['match_score'] <= 100, rec)
    print('   match:', rec[0]['match_score'], rec[0]['match_reasons'])

    for path, who in [('/admin_dashboard', adm), ('/admin/uptime', adm), ('/client_dashboard', client), ('/', app.test_client())]:
        r = who.get(path)
        check(f'page renders: {path}', r.status_code == 200, r.status_code)
    page = adm.get('/admin_dashboard').get_data(as_text=True)
    check('admin dashboard: no static 99.9% tile', '99.9%' not in page and 'Dr. Smith' not in page)
    home = app.test_client().get('/').get_data(as_text=True)
    check('landing page: unsupported claims removed', '35%' not in home and 'HIPAA' not in home)
finally:
    admin = pymysql.connect(host='localhost', user='root', password='')
    with admin.cursor() as c:
        c.execute(f'DROP DATABASE IF EXISTS {TEST_DB}')
    admin.close()
    print('\nScratch database dropped.')

failed = [n for n, ok in results if not ok]
print(f'{len(results) - len(failed)}/{len(results)} checks passed')
sys.exit(1 if failed else 0)
