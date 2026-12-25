"""
Decides whether run 14 (CORN ordinal severity loss) reads severity better than run 6. Research only: severity was
removed from MindVision on 13 Dec 2026 (the user's choice), so a kept run 14 is reported, never deployed.

WHY (18 Dec 2026): the user asked for a new training run that uses a mathematical formula for learning, for both type
and severity, aiming at accuracy above 80%. loss_formula_screen.py trained only the output layers on run 6's frozen
encoder features with 13 severity formulas (models/loss_formula_study/screen_severity.json). Validation severity
accuracy, layers trained on the training posts: weighted cross-entropy (runs 1-12) 58.0%, CORN 63.1% (the highest),
squared EMD 62.2%, Poly-1 61.7%, plain cross-entropy 61.1%; macro-F1 0.477 / 0.491 / 0.497 / 0.483 / 0.487. No formula
came near 80%: half the validation posts are Minimal and half Moderate (45.5% / 45.6%), Mild has 29 posts, and the
best of 31 teams in the DepSign shared task reached 67.1% accuracy. 80% is stated as the user's goal, not a check.

WHAT RUN 14 IS (train_profiling_model.py --data dataset/processed_profiler_v2_sev --severity-loss corn): run 6's data
(13 types + 8,248 severity rows) and recipe (128 tokens, 3 epochs, batch 16, Adam 3e-5 decaying to 0, seed 42,
weighted type cross-entropy, --loss-norm weights) with ONE change: the severity output has K-1 = 3 logits trained with
the CORN loss (Shi, Cao & Raschka, 2023), no class weights; its level is the median of the level distribution.
Run 6 (the run whose severity was deployed until 13 Dec 2026) is the reference.

RULES, written on 18 Dec 2026 before run 14 was trained:
  Data     dataset/processed_profiler_v2_sev/val.csv. Both models read each post the training script's way (the
           first max_len = 128 tokens, as train_profiling_model.encode), computed here by read_first_tokens() for
           both, so neither uses a cache made another way.
           Severity: the 1,661 posts with a severity label; run 6's level = argmax, run 14's = median (labels.json
           severity_loss 'corn').
           Type: the 2,383 posts whose type is Normal or one of the 8 issues, read through those 9 of the 13 outputs.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of run 14 minus run 6.
  Keep run 14 only if ALL hold:
    1. severity accuracy                 the CI lies entirely above 0
    2. severity macro-F1                 the CI does not lie entirely below 0
    3. type macro-F1 over Normal + 8     the CI does not lie entirely below 0
    4. Suicidal risk AUC                 the CI does not lie entirely below 0
  Reported only: severity within one level and mean absolute error in levels, per-level F1 and recall, severity by
  source (DepSign dev, DepSeverity), type accuracy, whether severity accuracy reaches 80%.
  If kept: the test split is scored once (3,426 severity posts; DepSign test separately), both models read the same
  way. Nothing is deployed.

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_run14_candidate.py webapp/backend/models/mindvision_profiler_v2_run14_corn
Options: --out=<file> (default <candidate>/run14_candidate_comparison.json), --split=test (only after a keep).
A dry run with run 6 standing in for run 14 must give differences of 0.
"""
import json
import os
import sys
import time

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.metrics import f1_score, roc_auc_score
from transformers import AutoTokenizer, TFDistilBertModel

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DATA = os.path.join(ROOT, 'dataset', 'processed_profiler_v2_sev')
TYPES9 = ['Normal', 'Depression', 'Anxiety', 'Stress', 'Suicidal risk', 'Substance use', 'Psychosis', 'Bipolar', 'PTSD']
LEVELS = ['Minimal', 'Mild', 'Moderate', 'Severe']
RUN6 = os.path.join(HERE, 'models', 'mindvision_profiler_v2_run6_sev')
RESAMPLES, SEED = 2000, 42
GOAL = 0.80


def option(name, default):
    for a in sys.argv[2:]:
        if a.startswith(f'--{name}='):
            return a.split('=', 1)[1]
    return default


def paired(metric, y, a, b):
    rng, diffs = np.random.RandomState(SEED), []
    for _ in range(RESAMPLES):
        i = rng.randint(0, len(y), len(y))
        diffs.append(metric(y[i], b[i]) - metric(y[i], a[i]))
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    da, db = metric(y, a), metric(y, b)
    return {'run6': round(float(da), 4), 'candidate': round(float(db), 4), 'difference': round(float(db - da), 4),
            'difference_ci': [round(float(lo), 4), round(float(hi), 4)]}


def read_first_tokens(model_dir, texts):
    """Type probabilities (model's label order), severity levels and the level distribution, from the first max_len
    tokens (as train_profiling_model.encode / predict)."""
    with open(os.path.join(model_dir, 'labels.json'), encoding='utf-8') as f:
        meta = json.load(f)
    tok = AutoTokenizer.from_pretrained(model_dir)
    enc_model = TFDistilBertModel.from_pretrained(os.path.join(model_dir, 'encoder'))
    with np.load(os.path.join(model_dir, 'heads.npz')) as z:
        h = {k: z[k] for k in z.files}
    max_len = int(meta.get('max_len') or 128)
    corn = meta.get('severity_loss') == 'corn'
    types, sev, t0 = [], [], time.time()
    for i in range(0, len(texts), 64):
        enc = tok(texts[i:i + 64], truncation=True, padding='max_length', max_length=max_len, return_tensors='np')
        hidden = enc_model(input_ids=enc['input_ids'], attention_mask=enc['attention_mask'],
                           training=False).last_hidden_state[:, 0].numpy()
        pre = np.maximum(hidden @ h['pre_W'] + h['pre_b'], 0.0)
        types.append(tf.nn.softmax(pre @ h['type_W'] + h['type_b'], axis=-1).numpy())
        z = pre @ h['severity_W'] + h['severity_b']
        if corn:
            above = np.cumprod(1 / (1 + np.exp(-z)), axis=1)
            dist = np.concatenate([np.ones_like(above[:, :1]), above], 1) - np.concatenate([above, np.zeros_like(above[:, :1])], 1)
        else:
            dist = tf.nn.softmax(z, axis=-1).numpy()
        sev.append(dist)
        if (i // 64) % 20 == 0:
            print(f'  {os.path.basename(model_dir)}: {i + 64}/{len(texts)} ({time.time() - t0:.0f} s)', flush=True)
    dist = np.concatenate(sev)
    levels = (np.cumsum(dist, 1)[:, :-1] < 0.5).sum(1) if corn else dist.argmax(1)
    return np.concatenate(types), list(meta['type_labels']), levels, dist, corn


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    split = option('split', 'val')
    out_file = option('out', os.path.join(cand_dir, f'run14_candidate_comparison{"" if split == "val" else "_" + split}.json'))
    df = pd.read_csv(os.path.join(DATA, f'{split}.csv'))
    texts = df.text.astype(str).tolist()
    ta_raw, la, lev_a, dist_a, _ = read_first_tokens(RUN6, texts)
    tb_raw, lb, lev_b, dist_b, corn_b = read_first_tokens(cand_dir, texts)

    s_rows = df.severity.values >= 0
    ys = df.severity.values[s_rows]
    sa, sb = lev_a[s_rows], lev_b[s_rows]
    t_rows = np.isin(df.type.values, [la.index(t) for t in TYPES9]) & (df.type.values >= 0)
    yt = np.array([TYPES9.index(la[v]) for v in df.type.values[t_rows]])
    ta = ta_raw[t_rows][:, [la.index(t) for t in TYPES9]]
    tb = tb_raw[t_rows][:, [lb.index(t) for t in TYPES9]]

    acc = lambda y, p: float((p == y).mean())
    macro4 = lambda y, p: f1_score(y, p, average='macro', labels=[0, 1, 2, 3], zero_division=0)
    t_acc = lambda y, p: float((p.argmax(1) == y).mean())
    t_macro = lambda y, p: f1_score(y, p.argmax(1), average='macro', labels=list(range(9)), zero_division=0)
    s_idx = TYPES9.index('Suicidal risk')
    out = {'candidate': os.path.basename(cand_dir), 'split': split, 'candidate_corn': corn_b,
           'severity_posts': int(s_rows.sum()), 'type_posts': int(t_rows.sum()),
           'severity_accuracy': paired(acc, ys, sa, sb),
           'severity_macro_f1': paired(macro4, ys, sa, sb),
           'type_macro_f1': paired(t_macro, yt, ta, tb),
           'suicidal_risk_auc': paired(lambda y, p: roc_auc_score(y == s_idx, p[:, s_idx]), yt, ta, tb),
           'type_accuracy': {'run6': round(t_acc(yt, ta), 4), 'candidate': round(t_acc(yt, tb), 4)}}
    out['severity_within_one_level'] = {n: round(float((np.abs(p - ys) <= 1).mean()), 4) for n, p in (('run6', sa), ('candidate', sb))}
    out['severity_mae_levels'] = {n: round(float(np.abs(p - ys).mean()), 4) for n, p in (('run6', sa), ('candidate', sb))}
    out['severity_per_level'] = {lvl: {n: {'f1': round(float(f1_score(ys == k, p == k, zero_division=0)), 4),
                                          'recall': round(float((p[ys == k] == k).mean()), 4) if (ys == k).any() else None,
                                          'predicted_share': round(float((p == k).mean()), 4)}
                                       for n, p in (('run6', sa), ('candidate', sb))}
                                 for k, lvl in enumerate(LEVELS)}
    src = df.source.values[s_rows]
    out['severity_by_source'] = {s: {'posts': int((src == s).sum()), **{n: {
        'accuracy': round(acc(ys[src == s], p[src == s]), 4), 'macro_f1': round(float(macro4(ys[src == s], p[src == s])), 4)}
        for n, p in (('run6', sa), ('candidate', sb))}} for s in sorted(set(src))}
    out['severity_accuracy_reaches_80pct'] = {n: bool(acc(ys, p) >= GOAL) for n, p in (('run6', sa), ('candidate', sb))}
    out['majority_level_accuracy'] = round(float(np.bincount(ys).max() / len(ys)), 4)

    if split == 'val':
        checks = {
            '1 severity accuracy better': out['severity_accuracy']['difference_ci'][0] > 0,
            '2 severity macro-F1 not worse': out['severity_macro_f1']['difference_ci'][1] >= 0,
            '3 type macro-F1 not worse': out['type_macro_f1']['difference_ci'][1] >= 0,
            '4 suicidal AUC not worse': out['suicidal_risk_auc']['difference_ci'][1] >= 0,
        }
        out['checks'] = {k: bool(v) for k, v in checks.items()}
        out['keep_candidate'] = bool(all(checks.values()))
    print(json.dumps(out, indent=1))
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', out_file)


if __name__ == '__main__':
    main()
