"""
Adds a type profile (probability of each mental health type, severity per type, reasons) to journal
entries written before the v2 profiling model existed, so counselors see the graph for them too.

Only the new AIRiskProfile columns are filled (risk_primary_condition, risk_profile_detail,
risk_model_version). The level and risk index saved at the time, the client's risk level and all
triage cases stay exactly as they were. Each profile records that it was re-analysed and which level
was saved originally. Questionnaires count as they stood on the journal's own date.
Safe to run more than once: entries that already have a profile are skipped. After retraining the model,
--redo also replaces the profiles this script wrote earlier (never those made when a journal was submitted).

Back up first:  /c/xampp/mysql/bin/mysqldump.exe -u root mindvision > backup.sql
Run from webapp/:
  venv/Scripts/python.exe backfill_profiles.py           (dry run: shows what would change)
  venv/Scripts/python.exe backfill_profiles.py --apply   (writes the profiles)
  venv/Scripts/python.exe backfill_profiles.py --redo [--apply]   (also redo earlier re-analyses)
"""
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')

from modules.common import (  # noqa: E402  (loads the profiling model)
    get_db, risk_analyzer_model, decrypt_text, encrypt_text, recent_questionnaire_rows
)


def _made_by_backfill(detail):
    """True if a stored profile was written by this script (not when the journal was submitted)."""
    try:
        return 'reanalysed' in json.loads(decrypt_text(detail))
    except (ValueError, TypeError):
        return False


def backfill(apply=False, redo=False):
    conn = get_db()
    done = skipped = 0
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ca.ca_id, ca.client_id, ca.ca_journal, ca.ca_submitted_at,
                       ap.risk_profile_id, ap.risk_sentiment_result, ap.risk_profile_detail,
                       c.client_age_group, c.client_gender, c.client_employment_status
                FROM ClinicalAssessment ca
                JOIN AIRiskProfile ap ON ap.ca_id = ca.ca_id
                JOIN Client c ON c.client_id = ca.client_id
                WHERE ca.ca_type = 'NLP_Journal' AND ca.ca_status = 'Completed'
                ORDER BY ca.ca_submitted_at
            """)
            # Without a profile; with --redo also those this script wrote before (e.g. after retraining)
            rows = [r for r in cur.fetchall() if not r['risk_profile_detail']
                    or (redo and _made_by_backfill(r['risk_profile_detail']))]
            print(f"{len(rows)} journal entries {'to re-analyse' if redo else 'have no type profile yet'} "
                  f"(model: {risk_analyzer_model.model_version}).")
            for r in rows:
                text = decrypt_text(r['ca_journal']) if r['ca_journal'] else ''
                # Placeholders: decryption failed, or a record replaced after the dev key was lost.
                if not text or text.startswith(('[Confidential Encrypted Content', '[Record unavailable')):
                    skipped += 1
                    print(f"  ca_id {r['ca_id']}: skipped (journal text unreadable)")
                    continue
                as_of = r['ca_submitted_at'] or datetime.now()
                result = risk_analyzer_model.analyze_journal(
                    text,
                    demographic_context={'age_group': r['client_age_group'], 'gender': r['client_gender'],
                                         'employment_status': r['client_employment_status']},
                    questionnaires=recent_questionnaire_rows(cur, r['client_id'], as_of=as_of),
                    as_of=as_of)
                profile = result['profile']
                profile['reanalysed'] = {'date': datetime.now().strftime('%Y-%m-%d'),
                                         'saved_level': r['risk_sentiment_result']}
                print(f"  ca_id {r['ca_id']} ({as_of:%Y-%m-%d}): saved level {r['risk_sentiment_result']}, "
                      f"profile {profile['overall']['tier']} by {profile['overall']['deciding_type']}, "
                      f"most likely {profile['overall']['primary_type']}")
                if apply:
                    cur.execute("""
                        UPDATE AIRiskProfile
                        SET risk_primary_condition = %s, risk_profile_detail = %s, risk_model_version = %s
                        WHERE risk_profile_id = %s
                    """, (result['primary_type'], encrypt_text(json.dumps(profile)), result['model_version'],
                          r['risk_profile_id']))
                done += 1
        if apply:
            conn.commit()
    finally:
        conn.close()
    print(f"{'Updated' if apply else 'Would update'} {done} entries; skipped {skipped}.")
    return done, skipped


if __name__ == '__main__':
    backfill(apply='--apply' in sys.argv, redo='--redo' in sys.argv)
