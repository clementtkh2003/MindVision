"""Label check for a profiling model: (1) how many of Sarkar's posts are also DepSeverity posts and how DepSeverity
rated them (data only), (2) the model's most likely type for DepSeverity's held-out posts (validation + test rows of
that run's split; validation only picks the epoch), (3) the Figure 5.2a journal and its parts. Pass the split the
model was trained on (dataset/processed_profiler_v2 for the deployed model).
Usage: webapp/venv/Scripts/python.exe -I webapp/backend/label_check.py <model_dir> <split_dir>   -> <model_dir>/label_check.json"""
import collections
import json
import os
import sys

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd  # noqa: E402
import text_cleaning  # noqa: E402
from profiling_data import DATA, _key  # noqa: E402
from risk_analyzer import RiskAnalyzer  # noqa: E402

model_dir, split_dir = sys.argv[1], sys.argv[2]
out = {'model_dir': model_dir, 'split_dir': split_dir}

# (1) overlap, from the raw files
sar = pd.read_csv(os.path.join(DATA, 'Sentiment Analysis for Mental Health by Suchintika Sarkar.csv')).dropna(subset=['statement', 'status'])
dep = pd.read_csv(os.path.join(DATA, 'DepSeverity_Naseem2022', 'Reddit_depression_dataset.csv')).dropna()
rating = {_key(text_cleaning.clean_text(t)): lab.strip().lower() for t, lab in zip(dep.text.astype(str), dep.label)}
overlap = {}
for status in ('Stress', 'Normal'):
    keys = {_key(text_cleaning.clean_text(t)) for t in sar[sar.status == status].statement.astype(str)}
    by = collections.Counter(rating[k] for k in keys if k in rating)
    overlap[status] = {'distinct_posts': len(keys), 'also_in_depseverity': sum(by.values()), 'by_rating': dict(by)}
out['depseverity_posts'] = len(dep)
out['overlap'] = overlap
print(json.dumps(overlap))

# (2) DepSeverity held-out posts
an = RiskAnalyzer(model_dir)
held = pd.concat([pd.read_csv(os.path.join(split_dir, f'{n}.csv')) for n in ('val', 'test')])
held = held[held.source == 'DepSeverity']
reading = {}
for name, g in (('rated mild to severe', held[held.severity >= 1]), ('rated minimum', held[held.severity == 0])):
    tops = collections.Counter()
    for t in g.text.astype(str):
        types, _, _ = an._predict(t)
        tops[max(types, key=types.get)] += 1
    reading[name] = {'n': len(g), 'top_type_share': {k: round(v / len(g), 4) for k, v in tops.most_common()}}
    print(name, reading[name])
out['depseverity_heldout_top_type'] = reading

# (3) the Figure 5.2a journal and its parts
D = ("For the past three weeks I have felt down almost every day and nothing I used to enjoy interests me anymore. "
     "I am exhausted all the time, I barely sleep and I keep thinking I am a failure.")
W = "I also worry constantly about everything and I cannot stop the worrying, my heart races and I feel restless."
C = "I have stopped going to my classes because I cannot concentrate."
parts = {'whole journal': ' '.join([D, W, C]), 'depressive sentences only': D, 'worry sentence only': W,
         'test journal (depressive sentences + classes)': ' '.join([D, C])}
out['figure_journal'] = {}
for name, text in parts.items():
    types, _, _ = an._predict(text_cleaning.clean_text(text))
    out['figure_journal'][name] = [[k, round(float(v), 4)] for k, v in sorted(types.items(), key=lambda kv: -kv[1])[:3]]
    print(name, out['figure_journal'][name])
with open(os.path.join(model_dir, 'label_check.json'), 'w', encoding='utf-8') as f:
    json.dump(out, f, indent=2)
print('saved', os.path.join(model_dir, 'label_check.json'))
