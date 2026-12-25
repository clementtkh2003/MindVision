"""
Effect of the suicide review flag (SUICIDE_REVIEW_PROBABILITY) on psychiatrist-labelled users
(Gaur et al., 2019; 500 Reddit users, never used for training or to choose the cut-off).

RULES, written before running:
  Each post goes through the app's path (model, then build_profile), cut at 10,000 characters, with and without the
  flag; the model runs once per post. A user counts as detected when any post grades Suicidal risk Moderate or Severe
  (wording rules or flag; crisis wording counts as in the app). A second row counts users with any post that opens
  triage for any type.
  Suicidal users: labels Ideation, Behavior, Attempt. Not suicidal: Supportive, Indicator.

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/suicide_review_check.py [--model=<dir>]
Writes <model>/suicide_review_check.json (default model: models/mindvision_profiler_v2; a candidate is scored with the
cut-off chosen for it, script_options.apply_suicide_cutoff)
"""
import ast
import json
import os
import sys
import time

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np
import pandas as pd

import clinical_standards as cs  # noqa: E402
from profiling_data import ROOT  # noqa: E402
from risk_analyzer import RiskAnalyzer, detect_crisis_language  # noqa: E402
from script_options import apply_suicide_cutoff, model_dir  # noqa: E402
from text_cleaning import clean_text  # noqa: E402

MODEL_DIR = model_dir()
CUT = apply_suicide_cutoff(MODEL_DIR)


def post_result(an, text):
    types, severity, _, triage = an._predict_all(clean_text(text))
    terms, out = detect_crisis_language(text), []
    for cut in (9.0, CUT):                       # 9.0 = flag switched off
        cs.SUICIDE_REVIEW_PROBABILITY = cut
        pr = cs.build_profile(text, types, severity, None, terms, triage_probs=triage)
        sr = next((p['tier'] for p in pr['profiles'] if p['type'] == 'Suicidal risk'), 'Minimal')
        out.append((cs.RANK[sr] >= 2, cs.RANK[pr['overall']['tier']] >= 2))
    cs.SUICIDE_REVIEW_PROBABILITY = CUT
    return out


def rates(pred, true):
    tp, fp = int((pred & true).sum()), int((pred & ~true).sum())
    return {'recall': round(tp / int(true.sum()), 4), 'precision': round(tp / max(tp + fp, 1), 4),
            'false_alarm_rate': round(fp / int((~true).sum()), 4)}


def main():
    an = RiskAnalyzer(MODEL_DIR)
    assert an.model is not None, 'trained model not found'
    g = pd.read_csv(os.path.join(ROOT, 'dataset', 'Reddit_CSSRS_Gaur2019', '500_Reddit_users_posts_labels.csv'))
    true = g.Label.isin(['Ideation', 'Behavior', 'Attempt']).values
    t0, n_posts, rows = time.time(), 0, []
    for i, raw in enumerate(g.Post):
        try:
            posts = ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            posts = [raw]
        hits = np.zeros((2, 2), bool)            # [off/on][suicidal, triage]
        for post in posts:
            text = str(post)[:10000]
            if text.strip():
                hits |= np.array(post_result(an, text))
                n_posts += 1
        rows.append(hits)
        if (i + 1) % 50 == 0:
            print(f'  {i + 1}/{len(g)} users, {n_posts} posts ({n_posts / (time.time() - t0):.1f}/s)', flush=True)
    H = np.array(rows)
    out = {'users': len(g), 'suicidal_users': int(true.sum()), 'posts': n_posts, 'cutoff': CUT,
           'suicidal_risk_graded_moderate_plus': {'without_flag': rates(H[:, 0, 0], true), 'with_flag': rates(H[:, 1, 0], true)},
           'opens_triage_any_type': {'without_flag': rates(H[:, 0, 1], true), 'with_flag': rates(H[:, 1, 1], true)}}
    out['detected_by_label_with_flag'] = {k: round(float(H[(g.Label == k).values][:, 1, 0].mean()), 4) for k in g.Label.unique()}
    out['detected_by_label_without_flag'] = {k: round(float(H[(g.Label == k).values][:, 0, 0].mean()), 4) for k in g.Label.unique()}
    print(json.dumps(out, indent=1))
    with open(os.path.join(MODEL_DIR, 'suicide_review_check.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
