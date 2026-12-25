"""
Decides whether run 13 (a type-only model, Normal + 8 issues, 256 tokens) may replace the deployed model (run 6).

WHY: on 14 Dec 2026 the user chose to remove severity from MindVision: the journal analysis reads only the probability
of each type of mental health issue; only crisis wording and the suicide review flag (Suicidal risk probability at or
above the cut-off) still open a triage case from a journal, and PHQ-9, GAD-7 and DASS-21 keep their bands and triage.
DepSeverity and DepSign leave the training data and the tests. The user asked for a model trained for type accuracy
only, with type accuracy above 80% on the held-out test split.

WHAT RUN 13 IS (train_profiling_model.py --data dataset/processed_types_v3 --heads type --max-len 256): one DistilBERT
encoder (distilbert-base-uncased) with a 9-output type head (Normal + Depression, Anxiety, Stress, Suicidal risk,
Substance use, Psychosis, Bipolar, PTSD) and no severity output, trained on the 20,074 type rows of run 6's training
split minus the 4 dropped types (build_type_data.py; the splits of every post are run 6's). Kept from run 6: 3 epochs,
batch 16, Adam 3e-5 decaying linearly to 0, seed 42, balanced type weights, the default loss averaging. Changed
together, on purpose, to reach the goal: no severity rows (as run 12), 9 outputs (as run 8), 256 tokens (as runs 5
and 10). The epoch is chosen by type macro-F1 on the validation split.

WHAT WAS SEEN BEFORE THIS RULE, on these 2,383 validation posts (type accuracy over Normal + 8): run 6 77.17%, run 8
(9 outputs) 79.02%, run 10 (256 tokens) 79.52%, run 12 (type only) 79.69%, run 5 79.35%, the run 5 + run 6 mean 79.82%;
none reached 80%. Runs 8 and 12 were worse than run 6 on the Hasan & Saquer multi-class set (accuracy 71.27% against
68.27% and 70.94%). Under the new triage, run 6's saved Hasan predictions give: suicidal posts opening a case
(crisis wording or Suicidal risk >= 0.20) 89.57% (93.56% under the old engine), their non-suicidal posts 15.0%.
Run 13 itself has not been trained or seen.

RULES, written on 14 Dec 2026 before run 13 was trained:
  Data       dataset/processed_types_v3/val.csv (2,383 type posts; column old_row = row in
             dataset/processed_profiler_v2_sev/val.csv). Each model is read the app's way: the text in overlapping
             windows of the model's own max_len (32 tokens shared, at most 40 windows), type probabilities averaged
             over the windows. Run 6's probabilities are its cached validation_probabilities.npz in
             models/mindvision_profiler_v2_run6_sev (13 outputs; its Normal + 8 columns are used, as the app does).
             Run 13's are computed by read_app_way() below, which does not import the app's code (the app is being
             changed while run 13 trains), and cached in its folder.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of run 13 minus run 6.
  Keep run 13 only if ALL hold:
    1. type accuracy over Normal + 8      the CI lies entirely above 0
    2. type macro-F1 over Normal + 8      the CI does not lie entirely below 0
    3. each type's F1 (one against rest)  for no type does the CI lie entirely below 0
    4. Suicidal risk AUC                  the CI does not lie entirely below 0
    5. suicidal posts at the 20% flag     run 13 >= run 6 - 1 percentage point (the flag is now the main way a
                                          journal reaches a counselor)
    6. type accuracy                      run 13 >= 80.00% on these validation posts (the user's goal); if it is
                                          missed here, the test split is not scored
  Reported only: per-type F1 and recall, type accuracy by length (<=126, 127-254, >254 tokens, counted with run 6's
  tokenizer, the same vocabulary), Normal posts with an issue at 15%, seconds per text (not timed back to back).
  If it is kept (checks after the keep; their script is written after the app's severity removal, before any of them
  is run): the suicide review cut-off is chosen again on the validation split (highest F2); the app's own reader must
  give run 13 the same type probabilities as read_app_way() on the validation posts (largest difference < 1e-5);
  the test split is scored once (2,394 posts, Normal + 8, read as evaluate_profiler reads every run: first max_len
  tokens; the app-path figure is reported too); run 6 and run 13 are timed back to back against the 150 ms target;
  the Hasan & Saquer sets are scored (validate_external.py).
  It is deployed only if the user agrees AND
    a. test split type accuracy (evaluate_profiler's reading) >= 80.00% (the user's goal), AND
    b. on the Hasan & Saquer suicidality set, suicidal posts opening a case under the new triage (crisis wording or
       Suicidal risk >= run 13's chosen cut-off) >= 88.57% (run 6's 89.57% under the same triage minus 1 point).
  The Hasan multi-class result is reported against run 6 (71.27% accuracy, macro-F1 0.773 over 6 classes) for the
  user's decision; it is not a gate.

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_run13_candidate.py webapp/backend/models/mindvision_profiler_v3_run13_types256
Options: --out=<file> (default <candidate_dir>/run13_candidate_comparison.json), --cache=<file> (default
         <candidate_dir>/validation_probabilities.npz). A dry run with run 6 standing in for run 13 must give
         differences of 0 (its 13 outputs are read through Normal + 8 like the deployed model).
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
VAL = os.path.join(ROOT, 'dataset', 'processed_types_v3', 'val.csv')
SUMMARY = os.path.join(ROOT, 'dataset', 'processed_types_v3', 'summary.json')
FULL_VAL = os.path.join(ROOT, 'dataset', 'processed_profiler_v2_sev', 'val.csv')
RUN6 = os.path.join(HERE, 'models', 'mindvision_profiler_v2_run6_sev')
RESAMPLES, SEED = 2000, 42
OVERLAP, MAX_WINDOWS = 32, 40           # as risk_analyzer (_WINDOW_OVERLAP, _MAX_CHUNKS) on 14 Dec 2026
LENGTH_BANDS = (('<=126 tokens', 0, 126), ('127-254 tokens', 127, 254), ('>254 tokens', 255, 10 ** 9))
GOAL = 0.80


def option(name, default):
    for a in sys.argv[2:]:
        if a.startswith(f'--{name}='):
            return a.split('=', 1)[1]
    return default


def paired(metric, y, a, b):
    """metric(y, run 6), metric(y, run 13) and the bootstrap CI of the difference (as compare_candidate.paired)."""
    rng, diffs = np.random.RandomState(SEED), []
    for _ in range(RESAMPLES):
        i = rng.randint(0, len(y), len(y))
        diffs.append(metric(y[i], b[i]) - metric(y[i], a[i]))
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    da, db = metric(y, a), metric(y, b)
    return {'deployed': round(float(da), 4), 'candidate': round(float(db), 4), 'difference': round(float(db - da), 4),
            'difference_ci': [round(float(lo), 4), round(float(hi), 4)]}


def read_app_way(model_dir, texts):
    """Type probabilities read as the app reads a journal (risk_analyzer._predict, 14 Dec 2026), in the model's
    own label order, and seconds per text."""
    with open(os.path.join(model_dir, 'labels.json'), encoding='utf-8') as f:
        meta = json.load(f)
    tok = AutoTokenizer.from_pretrained(model_dir)
    enc_model = TFDistilBertModel.from_pretrained(os.path.join(model_dir, 'encoder'))
    with np.load(os.path.join(model_dir, 'heads.npz')) as z:
        heads = {k: z[k] for k in ('pre_W', 'pre_b', 'type_W', 'type_b')}
    max_len = int(meta.get('max_len') or 128)
    size = max_len - 2
    stride = size - OVERLAP
    out, t0 = [], time.time()
    for i, text in enumerate(texts):
        ids = tok(text, add_special_tokens=False, truncation=False)['input_ids'] or []
        windows, start = [], 0
        while True:
            windows.append(ids[start:start + size])
            if start + size >= len(ids) or len(windows) >= MAX_WINDOWS:
                break
            start += stride
        batch = tok.pad({'input_ids': [tok.build_inputs_with_special_tokens(w) for w in windows]}, padding=True,
                        return_tensors='tf')
        hidden = enc_model(input_ids=batch['input_ids'], attention_mask=batch['attention_mask'],
                           training=False).last_hidden_state[:, 0].numpy()
        h = np.maximum(hidden @ heads['pre_W'] + heads['pre_b'], 0.0)
        out.append(tf.nn.softmax(h @ heads['type_W'] + heads['type_b'], axis=-1).numpy().mean(axis=0))
        if (i + 1) % 500 == 0:
            print(f'  {i + 1}/{len(texts)} ({(i + 1) / (time.time() - t0):.1f}/s)', flush=True)
    return np.array(out), list(meta['type_labels']), (time.time() - t0) / len(texts)


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    out_file = option('out', os.path.join(cand_dir, 'run13_candidate_comparison.json'))
    cache = option('cache', os.path.join(cand_dir, 'validation_probabilities.npz'))
    with open(SUMMARY, encoding='utf-8') as f:
        types9 = json.load(f)['type_labels']
    val, full = pd.read_csv(VAL), pd.read_csv(FULL_VAL)
    rows = val.old_row.values
    assert (full.text.values[rows] == val.text.values).all(), 'old_row does not point at the same posts'
    y = val.type.values

    with open(os.path.join(RUN6, 'labels.json'), encoding='utf-8') as f:
        labels6 = json.load(f)['type_labels']
    with np.load(os.path.join(RUN6, 'validation_probabilities.npz')) as z:
        assert len(z['types']) == len(full), 'run 6 cache does not match its validation file'
        ta, sec_a = z['types'][rows][:, [labels6.index(t) for t in types9]], float(z['seconds_per_text'])

    if os.path.exists(cache):
        with np.load(cache) as z:
            tb_raw, labels_b, sec_b = z['types'], [str(t) for t in z['labels']], float(z['seconds_per_text'])
        assert len(tb_raw) == len(val), f'{cache} does not match the validation file'
    else:
        tb_raw, labels_b, sec_b = read_app_way(cand_dir, val.text.astype(str).tolist())
        np.savez(cache, types=tb_raw, labels=np.array(labels_b), seconds_per_text=sec_b)
    tb = tb_raw[:, [labels_b.index(t) for t in types9]]
    with open(os.path.join(cand_dir, 'labels.json'), encoding='utf-8') as f:
        meta = json.load(f)

    n, s_idx, normal = len(types9), types9.index('Suicidal risk'), types9.index('Normal')
    acc = lambda yy, p: float((p.argmax(1) == yy).mean())
    macro = lambda yy, p: f1_score(yy, p.argmax(1), average='macro', labels=list(range(n)), zero_division=0)
    one = lambda k: (lambda yy, p: f1_score(yy == k, p.argmax(1) == k, zero_division=0))
    out = {'candidate': os.path.basename(cand_dir), 'candidate_max_len': meta.get('max_len'),
           'candidate_heads': meta.get('heads', 'both'), 'candidate_type_labels': labels_b,
           'deployed': 'run 6 (Normal + 8 of its 13 outputs)', 'type_posts': int(len(y)),
           'type_accuracy': paired(acc, y, ta, tb),
           'type_macro_f1': paired(macro, y, ta, tb),
           'type_f1': {t: paired(one(k), y, ta, tb) for k, t in enumerate(types9)},
           'suicidal_risk_auc': paired(lambda yy, p: roc_auc_score(yy == s_idx, p[:, s_idx]), y, ta, tb)}
    flag = lambda p: float((p[y == s_idx, s_idx] >= 0.20).mean())
    out['suicidal_at_20pct'] = {'deployed': round(flag(ta), 4), 'candidate': round(flag(tb), 4),
                                'posts': int((y == s_idx).sum())}
    out['type_recall'] = {t: {name: round(float((p.argmax(1)[y == k] == k).mean()), 4) for name, p in
                              (('deployed', ta), ('candidate', tb))} for k, t in enumerate(types9)}
    issues = [k for k in range(n) if k != normal]
    out['normal_posts_with_an_issue_at_15pct'] = {
        name: round(float((p[y == normal][:, issues] >= 0.15).any(1).mean()), 4) for name, p in
        (('deployed', ta), ('candidate', tb))}

    checks = {
        '1 type accuracy better': out['type_accuracy']['difference_ci'][0] > 0,
        '2 type macro-F1 not worse': out['type_macro_f1']['difference_ci'][1] >= 0,
        '3 no type clearly worse': all(v['difference_ci'][1] >= 0 for v in out['type_f1'].values()),
        '4 suicidal AUC not worse': out['suicidal_risk_auc']['difference_ci'][1] >= 0,
        '5 suicidal flag share within 1 point': out['suicidal_at_20pct']['candidate'] >= out['suicidal_at_20pct']['deployed'] - 0.01,
        '6 type accuracy at least 80%': out['type_accuracy']['candidate'] >= GOAL,
    }
    out['checks'] = {k: bool(v) for k, v in checks.items()}
    out['keep_candidate'] = bool(all(checks.values()))

    tok = AutoTokenizer.from_pretrained(RUN6)
    n_tok = np.array([len(tok(t, add_special_tokens=False)['input_ids']) for t in val.text.astype(str)])
    out['by_length'] = {}
    for name, lo, hi in LENGTH_BANDS:
        m = (n_tok >= lo) & (n_tok <= hi)
        out['by_length'][name] = {'type_posts': int(m.sum()), 'type_accuracy': {
            'deployed': round(acc(y[m], ta[m]), 4), 'candidate': round(acc(y[m], tb[m]), 4)}}
    out['seconds_per_text'] = {'deployed': round(sec_a, 4), 'candidate': round(sec_b, 4),
                               'note': 'from the caches, not timed back to back'}
    print(json.dumps(out, indent=1))
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', out_file)


if __name__ == '__main__':
    main()
