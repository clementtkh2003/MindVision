"""
Decides whether run 15 (R-Drop on the type loss) may replace the deployed model (run 13).

WHY (18 Dec 2026): the user asked for a new training run that uses a mathematical formula for learning, for both type
and severity, aiming at accuracy above 80%. loss_formula_screen.py trained only the output layers on run 13's frozen
encoder features with 8 formulas (models/loss_formula_study/screen_type.json): validation type accuracy 79.5% to 80.8%
for all of them (weighted cross-entropy, as runs 1-13, 80.1%; label smoothing 80.6%; LDAM-DRW 80.8%; focal 79.5%),
within about a point and run-to-run noise. An output-layer formula on fixed features cannot do much, so the formula has
to act on the encoder during fine-tuning. R-Drop (Liang et al., 2021) does: each batch passes through the model twice
with different dropout masks, and the loss adds the symmetric KL divergence between the two predicted distributions,
L = 1/2 (CE_1 + CE_2) + alpha * 1/2 (KL(p_1 || p_2) + KL(p_2 || p_1)), alpha = 1.0 (fixed here, not tuned).
Run 13 (deployed since 14 Dec 2026): validation 81.54% read the app's way, test split 80.45% (app path) and 79.66%
(first 256 tokens, the reading of run 13's deployment gate, which it missed by 9 posts).

WHAT RUN 15 IS (train_profiling_model.py --data dataset/processed_types_v3 --heads type --max-len 256 --type-loss
rdrop): run 13's data and recipe (9 outputs, 256 tokens, 3 epochs, batch 16, Adam 3e-5 decaying to 0, seed 42,
balanced type weights, --loss-norm weights, epoch chosen by validation type macro-F1) with ONE change: the R-Drop term.

RULES, written on 18 Dec 2026 before run 15 was trained:
  Data     dataset/processed_types_v3/val.csv (2,383 posts). Each model is read the app's way by
           compare_run13_candidate.read_app_way (windows of the model's max_len, 32 tokens shared, at most 40,
           probabilities averaged; that file is fixed by run 13's rule_fingerprint.txt). Run 13's probabilities are
           its cached models/mindvision_profiler_v3_run13_types256/validation_probabilities.npz (made by that function).
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of run 15 minus run 13.
  Keep run 15 only if ALL hold:
    1. type accuracy                     the CI lies entirely above 0
    2. type macro-F1                     the CI does not lie entirely below 0
    3. each type's F1 (one against rest) for no type does the CI lie entirely below 0
    4. Suicidal risk AUC                 the CI does not lie entirely below 0
    5. suicidal posts flagged at 0.15    run 15's count >= run 13's count - 1% of the suicidal posts, compared
       (the deployed cut-off)            exactly (no rounding)
  Reported only: per-type F1 and recall, accuracy by length (<=126, 127-254, >254 tokens), Normal posts with an issue
  at 15%, accuracy on the first 256 tokens only, seconds per text (not timed back to back).
  If kept: the suicide review cut-off is chosen again on the validation split; the test split is scored once
  (evaluate_profiler.py, both readings, against run 13's evaluation.json); run 13 and run 15 are timed back to back;
  the Hasan & Saquer sets are scored (validate_external.py).
  It is deployed only if the user agrees AND
    a. test split type accuracy on the first 256 tokens >= 80.00% (the user's goal) and the app path >= run 13's
       80.45%, AND
    b. Hasan & Saquer suicidal posts opening a case (crisis wording or Suicidal risk >= run 15's cut-off) >= 88.17%
       (run 13's 89.17% minus 1 point).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_run15_candidate.py webapp/backend/models/mindvision_profiler_v3_run15_rdrop
Options: --out=<file> (default <candidate>/run15_candidate_comparison.json), --cache=<file> (default
<candidate>/validation_probabilities.npz). A dry run with run 13 standing in for run 15 must give differences of 0.
"""
import json
import os
import sys

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
import numpy as np
import pandas as pd
from sklearn.metrics import f1_score, roc_auc_score
from transformers import AutoTokenizer, TFDistilBertModel

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from compare_run13_candidate import LENGTH_BANDS, read_app_way  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
VAL = os.path.join(ROOT, 'dataset', 'processed_types_v3', 'val.csv')
RUN13 = os.path.join(HERE, 'models', 'mindvision_profiler_v3_run13_types256')
RESAMPLES, SEED = 2000, 42
CUTOFF = 0.15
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
    return {'run13': round(float(da), 4), 'candidate': round(float(db), 4), 'difference': round(float(db - da), 4),
            'difference_ci': [round(float(lo), 4), round(float(hi), 4)]}


def first_tokens(model_dir, texts):
    """Type probabilities from the first max_len tokens only (evaluate_profiler's reading), model's label order."""
    with open(os.path.join(model_dir, 'labels.json'), encoding='utf-8') as f:
        meta = json.load(f)
    tok = AutoTokenizer.from_pretrained(model_dir)
    enc_model = TFDistilBertModel.from_pretrained(os.path.join(model_dir, 'encoder'))
    with np.load(os.path.join(model_dir, 'heads.npz')) as z:
        h = {k: z[k] for k in ('pre_W', 'pre_b', 'type_W', 'type_b')}
    max_len, out = int(meta.get('max_len') or 128), []
    for i in range(0, len(texts), 32):
        enc = tok(texts[i:i + 32], truncation=True, padding='max_length', max_length=max_len, return_tensors='np')
        hidden = enc_model(input_ids=enc['input_ids'], attention_mask=enc['attention_mask'],
                           training=False).last_hidden_state[:, 0].numpy()
        z = np.maximum(hidden @ h['pre_W'] + h['pre_b'], 0.0) @ h['type_W'] + h['type_b']
        out.append(np.exp(z - z.max(1, keepdims=True)) / np.exp(z - z.max(1, keepdims=True)).sum(1, keepdims=True))
    return np.concatenate(out), list(meta['type_labels'])


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    out_file = option('out', os.path.join(cand_dir, 'run15_candidate_comparison.json'))
    cache = option('cache', os.path.join(cand_dir, 'validation_probabilities.npz'))
    val = pd.read_csv(VAL)
    y = val.type.values
    texts = val.text.astype(str).tolist()
    with open(os.path.join(RUN13, 'labels.json'), encoding='utf-8') as f:
        types9 = json.load(f)['type_labels']
    with np.load(os.path.join(RUN13, 'validation_probabilities.npz')) as z:
        assert len(z['types']) == len(val), 'run 13 cache does not match the validation file'
        labels_a = [str(t) for t in z['labels']]
        ta, sec_a = z['types'][:, [labels_a.index(t) for t in types9]], float(z['seconds_per_text'])
    if os.path.exists(cache):
        with np.load(cache) as z:
            tb_raw, labels_b, sec_b = z['types'], [str(t) for t in z['labels']], float(z['seconds_per_text'])
        assert len(tb_raw) == len(val), f'{cache} does not match the validation file'
    else:
        tb_raw, labels_b, sec_b = read_app_way(cand_dir, texts)
        np.savez(cache, types=tb_raw, labels=np.array(labels_b), seconds_per_text=sec_b)
    tb = tb_raw[:, [labels_b.index(t) for t in types9]]
    with open(os.path.join(cand_dir, 'labels.json'), encoding='utf-8') as f:
        meta = json.load(f)

    n, s_idx, normal = len(types9), types9.index('Suicidal risk'), types9.index('Normal')
    acc = lambda yy, p: float((p.argmax(1) == yy).mean())
    macro = lambda yy, p: f1_score(yy, p.argmax(1), average='macro', labels=list(range(n)), zero_division=0)
    one = lambda k: (lambda yy, p: f1_score(yy == k, p.argmax(1) == k, zero_division=0))
    out = {'candidate': os.path.basename(cand_dir), 'candidate_type_loss': meta.get('type_loss', 'ce'),
           'candidate_rdrop_alpha': meta.get('rdrop_alpha'), 'type_posts': int(len(y)),
           'type_accuracy': paired(acc, y, ta, tb),
           'type_macro_f1': paired(macro, y, ta, tb),
           'type_f1': {t: paired(one(k), y, ta, tb) for k, t in enumerate(types9)},
           'suicidal_risk_auc': paired(lambda yy, p: roc_auc_score(yy == s_idx, p[:, s_idx]), y, ta, tb)}
    suicidal = y == s_idx
    count_a, count_b = int((ta[suicidal, s_idx] >= CUTOFF).sum()), int((tb[suicidal, s_idx] >= CUTOFF).sum())
    out['suicidal_flagged_at_cutoff'] = {'cutoff': CUTOFF, 'posts': int(suicidal.sum()), 'run13': count_a,
                                         'candidate': count_b, 'allowed_minimum': count_a - 0.01 * int(suicidal.sum())}
    out['type_recall'] = {t: {name: round(float((p.argmax(1)[y == k] == k).mean()), 4) for name, p in
                              (('run13', ta), ('candidate', tb))} for k, t in enumerate(types9)}
    issues = [k for k in range(n) if k != normal]
    out['normal_posts_with_an_issue_at_15pct'] = {
        name: round(float((p[y == normal][:, issues] >= 0.15).any(1).mean()), 4) for name, p in
        (('run13', ta), ('candidate', tb))}
    out['type_accuracy_reaches_80pct'] = {'run13': acc(y, ta) >= GOAL, 'candidate': acc(y, tb) >= GOAL}

    checks = {
        '1 type accuracy better': out['type_accuracy']['difference_ci'][0] > 0,
        '2 type macro-F1 not worse': out['type_macro_f1']['difference_ci'][1] >= 0,
        '3 no type clearly worse': all(v['difference_ci'][1] >= 0 for v in out['type_f1'].values()),
        '4 suicidal AUC not worse': out['suicidal_risk_auc']['difference_ci'][1] >= 0,
        '5 suicidal flag within 1 point': count_b >= count_a - 0.01 * int(suicidal.sum()),
    }
    out['checks'] = {k: bool(v) for k, v in checks.items()}
    out['keep_candidate'] = bool(all(checks.values()))

    fa, la = first_tokens(RUN13, texts)
    fb, lb = first_tokens(cand_dir, texts)
    out['first_256_tokens_accuracy'] = {'run13': round(acc(y, fa[:, [la.index(t) for t in types9]]), 4),
                                        'candidate': round(acc(y, fb[:, [lb.index(t) for t in types9]]), 4)}
    tok = AutoTokenizer.from_pretrained(RUN13)
    n_tok = np.array([len(tok(t, add_special_tokens=False)['input_ids']) for t in texts])
    out['by_length'] = {}
    for name, lo, hi in LENGTH_BANDS:
        m = (n_tok >= lo) & (n_tok <= hi)
        out['by_length'][name] = {'type_posts': int(m.sum()), 'type_accuracy': {
            'run13': round(acc(y[m], ta[m]), 4), 'candidate': round(acc(y[m], tb[m]), 4)}}
    out['seconds_per_text'] = {'run13': round(sec_a, 4), 'candidate': round(sec_b, 4),
                               'note': 'from the caches, not timed back to back'}
    print(json.dumps(out, indent=1))
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', out_file)


if __name__ == '__main__':
    main()
