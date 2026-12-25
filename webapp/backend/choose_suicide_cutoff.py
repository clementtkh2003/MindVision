"""
Chooses the Suicidal risk probability from which a journal is sent to a counselor for review
(SUICIDE_REVIEW_PROBABILITY in clinical_standards.py).

CRITERION, written before running:
  Data       the validation split of the profiling model (dataset/processed_profiler_v2/val.csv), type-labelled posts
             only. The test split and the external validation sets are not read here.
  Detector   probability of Suicidal risk >= T (the model alone; the split holds cleaned text, so the wording rules
             of the standards engine cannot be measured on it).
  Choice     the T from 0.15 to 0.95 in steps of 0.05 with the highest F2 score. F2 weights recall over precision
             because a missed client costs more than an extra review. 0.15 is the existing level from which a type
             is profiled at all. If two values tie, the lower one is taken.
The test split (same detector, chosen T) is scored once afterwards and only reported.

Since 13 Dec 2026 this flag and crisis wording are the only ways a journal opens a triage case (risk_analyzer.py).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/choose_suicide_cutoff.py [--model=<dir>] [--data=<dir>]
Writes <model>/suicide_review_cutoff.json (default model: models/mindvision_profiler_v2). --data picks another split
folder (e.g. dataset/processed_types_v3 for a Normal + 8 model); its own type list is used.
"""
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

from risk_analyzer import RiskAnalyzer  # noqa: E402
from script_options import data_dir, data_type_labels, model_dir  # noqa: E402

MODEL_DIR, OUT = model_dir(), data_dir()
TYPE_LABELS = data_type_labels(OUT)
S = TYPE_LABELS.index('Suicidal risk')
GRID = [round(0.15 + 0.05 * i, 2) for i in range(17)]


def probabilities(analyzer, split):
    df = pd.read_csv(os.path.join(OUT, f'{split}.csv'))
    df = df[df.type >= 0].reset_index(drop=True)
    t0, p = time.time(), []
    for i, text in enumerate(df.text.astype(str)):
        types, _ = analyzer.predict_types(text)
        p.append(types['Suicidal risk'])
        if (i + 1) % 1000 == 0:
            print(f'  {split}: {i + 1}/{len(df)} ({(i + 1) / (time.time() - t0):.1f}/s)', flush=True)
    return df, np.array(p)


def score(df, p, t):
    y, d = (df.type == S).values, p >= t
    tp, fp, fn = int((d & y).sum()), int((d & ~y).sum()), int((~d & y).sum())
    prec, rec = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    f2 = 5 * prec * rec / max(4 * prec + rec, 1e-9)
    return {'cutoff': t, 'precision': round(prec, 4), 'recall': round(rec, 4), 'f2': round(f2, 4),
            'false_alarm_rate': round(fp / int((~y).sum()), 4)}


def main():
    an = RiskAnalyzer(MODEL_DIR)
    assert an.model is not None, 'trained model not found'
    df, p = probabilities(an, 'val')
    table = [score(df, p, t) for t in GRID]
    best = max(table, key=lambda r: (r['f2'], -r['cutoff']))
    out = {'criterion': 'highest F2 on the validation split', 'model': MODEL_DIR, 'data': OUT, 'validation': {'n': len(df), 'suicidal': int((df.type == S).sum()), 'table': table},
           'chosen': best}
    for r in table:
        print(r, '<-- chosen' if r is best else '', flush=True)

    tdf, tp = probabilities(an, 'test')
    out['test_at_chosen'] = {'n': len(tdf), 'suicidal': int((tdf.type == S).sum()), **score(tdf, tp, best['cutoff'])}
    y = (tdf.type != S).values & (tp >= best['cutoff'])
    out['test_at_chosen']['other_types_flagged'] = {TYPE_LABELS[k]: int(v) for k, v in tdf.type[y].value_counts().items()}
    print('test', out['test_at_chosen'])
    with open(os.path.join(MODEL_DIR, 'suicide_review_cutoff.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved suicide_review_cutoff.json')


if __name__ == '__main__':
    main()
