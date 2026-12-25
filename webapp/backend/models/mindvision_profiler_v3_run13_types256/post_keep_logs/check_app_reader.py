"""Run 13 after-keep check 2: the app's reader (risk_analyzer.RiskAnalyzer.predict_types) must give the same type
probabilities as the keep rule's own reader (compare_run13_candidate.read_app_way, cached in
<candidate>/validation_probabilities.npz) on the first N validation posts (default 200): largest difference < 1e-5.
Written on 13 Dec 2026 during run 13's training, before its keep rule was applied.
Run from the repository root: webapp/venv/Scripts/python.exe -I <this file> <candidate_dir> [--n=200]"""
import json
import os
import sys

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.getcwd()
sys.path.insert(0, os.path.join(ROOT, 'webapp', 'backend'))
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from risk_analyzer import RiskAnalyzer  # noqa: E402

cand = os.path.abspath(sys.argv[1])
n = int(next((a.split('=', 1)[1] for a in sys.argv[2:] if a.startswith('--n=')), 200))
val = pd.read_csv(os.path.join(ROOT, 'dataset', 'processed_types_v3', 'val.csv'))
with np.load(os.path.join(cand, 'validation_probabilities.npz')) as z:
    cached, labels = z['types'], [str(t) for t in z['labels']]
assert len(cached) == len(val), 'cache does not match the validation file'
an = RiskAnalyzer(model_dir=cand)
assert an.model is not None, 'the app could not load the candidate'
worst, worst_row = 0.0, None
for i, text in enumerate(val.text.astype(str).tolist()[:n]):
    probs, _ = an.predict_types(text)
    for t, p in probs.items():
        d = abs(p - float(cached[i, labels.index(t)]))
        if d > worst:
            worst, worst_row = d, (i, t)
ok = worst < 1e-5
out = {'posts': n, 'largest_difference': worst, 'where': worst_row, 'passes': ok, 'model_version': an.model_version}
with open(os.path.join(cand, 'app_reader_check.json'), 'w', encoding='utf-8') as f:
    json.dump(out, f, indent=2)
print('[reader]', json.dumps(out))
sys.exit(0 if ok else 1)
