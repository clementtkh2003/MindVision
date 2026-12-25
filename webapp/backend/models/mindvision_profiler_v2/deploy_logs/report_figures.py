"""Figures for the report about the deployed model (run 13), from the app's own reader on the held-out test split:
per-type results and confusion (app path), how often a second type is shown (15% or more), and the six sample
journals of measure_profiler.py read by the deployed analyzer with the deployed cut-off.
Run from the repository root: webapp/venv/Scripts/python.exe -I webapp/backend/models/mindvision_profiler_v2/deploy_logs/report_figures.py"""
import json, os, sys
os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'webapp', 'backend'))
import numpy as np
import pandas as pd
from risk_analyzer import RiskAnalyzer
import clinical_standards as cs
import measure_profiler

an = RiskAnalyzer(os.path.join(ROOT, 'webapp', 'backend', 'models', 'mindvision_profiler_v2'))
test = pd.read_csv(os.path.join(ROOT, 'dataset', 'processed_types_v3', 'test.csv'))
with open(os.path.join(ROOT, 'dataset', 'processed_types_v3', 'summary.json'), encoding='utf-8') as f:
    types = json.load(f)['type_labels']          # the 'type' column holds indices into this list
y = test['type'].astype(int).values
P = []
for i, t in enumerate(test.text.astype(str)):
    probs, _ = an.predict_types(t)
    P.append([probs.get(k, 0.0) for k in types])
    if (i + 1) % 500 == 0:
        print(i + 1, flush=True)
P = np.array(P)
pred = P.argmax(1)
out = {'model_version': an.model_version, 'cutoff': cs.SUICIDE_REVIEW_PROBABILITY, 'posts': int(len(y)),
       'accuracy': round(float((pred == y).mean()), 4), 'correct': int((pred == y).sum())}
conf = np.zeros((len(types), len(types)), int)
for a, b in zip(y, pred):
    conf[a, b] += 1
out['confusion'] = {'labels': types, 'rows_true_cols_pred': conf.tolist()}
pairs = [(types[a], types[b], int(conf[a, b])) for a in range(len(types)) for b in range(len(types)) if a != b]
out['top_mixups'] = sorted(pairs, key=lambda x: -x[2])[:8]
shown = (P >= 0.15).sum(1)
order = np.argsort(-P, 1)
out['second_type'] = {
    'two_or_more_at_15pct': round(float((shown >= 2).mean()), 4), 'two_or_more_count': int((shown >= 2).sum()),
    'three_or_more_at_15pct': round(float((shown >= 3).mean()), 4),
    'median_top1': round(float(np.median(P[np.arange(len(P)), order[:, 0]])), 4),
    'median_top2': round(float(np.median(P[np.arange(len(P)), order[:, 1]])), 4),
    'true_type_second': round(float((order[:, 1] == y).mean()), 4),
    'true_second_and_shown': round(float((P[np.arange(len(P)), y][order[:, 1] == y] >= 0.15).mean()), 4)}
from collections import Counter
pc = Counter()
for row in P:
    s = sorted([types[k] for k in np.where(row >= 0.15)[0]])
    if len(s) >= 2:
        for i in range(len(s)):
            for j in range(i + 1, len(s)):
                pc[(s[i], s[j])] += 1
out['second_type']['pairs'] = [[a, b, n] for (a, b), n in pc.most_common(6)]
out['samples'] = []
for text in measure_profiler.SAMPLES:
    res = an.analyze_journal(text)
    out['samples'].append({'text': text, 'top3': res['profile']['types'][:3], 'level': res['level'],
                           'reason': res['reason'], 'suicide_review': res['suicide_review']})
with open(os.path.join(HERE, 'report_figures.json'), 'w', encoding='utf-8') as f:
    json.dump(out, f, indent=1, ensure_ascii=False, default=str)
print(json.dumps({k: out[k] for k in ('accuracy', 'correct', 'top_mixups', 'second_type')}, indent=1))
