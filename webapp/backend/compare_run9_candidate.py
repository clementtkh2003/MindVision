"""
Decides whether run 9 (class weights that keep their effect) may replace the deployed model (run 6).

WHAT CHANGED (one variable): how each head's class-weighted loss is averaged in a batch (train_profiling_model.py
--loss-norm rows; see masked_loss). Runs 1-8 divided by the batch's sum of class weights. A batch of 16 holds about
3.5 severity rows, so that cancelled most of the weights: replaying run 6's batches, Mild got 6.9% of the severity
training signal instead of the intended 15.8%, Severe 19.3% instead of 28.2%, Minimal 38.7% instead of 27.9%.
Run 9 divides by the number of labelled rows, which gives 16.3% / 28.0% / 27.7% in the same replay (type head: Stress
7.2% -> 7.7%, the other types unchanged). Everything else is run 6's: its data (dataset/processed_profiler_v2_sev,
13 type outputs), 3 epochs, batch 16, Adam 3e-5 decaying linearly to 0, the same class weights (Mild capped at 5),
128 tokens, seed 42. Expected: better Mild and Severe severity; the type head should barely change.

RULES, written on 9 Dec 2026 before run 9 was trained:
  Data       run 6's validation posts as the app now reads them: dataset/processed_profiler_v2_8issues/val.csv (run 6's
             validation file minus the 4 dropped types: 2,383 type posts, 1,661 severity posts; column old_row = row in
             dataset/processed_profiler_v2_sev/val.csv), read the app's way (overlapping windows of 128 tokens, type
             probabilities averaged, severity from the most severe window), both models through their Normal + 8 outputs.
             Run 6's probabilities are its cached validation_probabilities.npz in models/mindvision_profiler_v2_run6_sev
             (same weights as the deployed model); run 9's are cached in its folder for the whole run 6 validation file.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of run 9 minus run 6 (compare_candidate.paired).
  Keep run 9 only if ALL hold:
    1. severity macro-F1                  the CI lies entirely above 0 (the reason for the change)
    2. type macro-F1 over Normal + 8      the CI does not lie entirely below 0
    3. each type's F1 (one against rest)  for no type does the CI lie entirely below 0
    4. Suicidal risk AUC                  the CI does not lie entirely below 0
    5. suicidal posts at the 20% flag     run 9 >= run 6 - 1 percentage point
    6. cases through the severity head    (top level Moderate/Severe with probability >= 0.5 and Depression >= 0.15,
                                          as clinical_standards.build_profile requires)
                                          experts' Moderate or Severe posts: run 9 >= run 6 - 1 point;
                                          experts' Severe posts: run 9 >= run 6 (not lower at all)
  Reported only: severity accuracy and F1 per level, the same checks over all 13 types on the whole validation file,
  Normal posts with an issue at 15%, seconds per text.
  If it is kept: the suicide review cut-off is chosen again on the validation split, the test split is scored once
  (run 9 and run 6 on the same posts), the Gaur users and the external sets are scored (validate_external.py _run9),
  as was done for run 8. It is deployed only if the user agrees AND, on the Hasan & Saquer suicidality set, the share
  of suicidal posts that open a case is no more than 1 point below run 6's 93.56% (stated here in advance).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_run9_candidate.py webapp/backend/models/mindvision_profiler_v2_run9_lossnorm
Writes <candidate_dir>/run9_candidate_comparison.json.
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
from sklearn.metrics import f1_score, roc_auc_score

import risk_analyzer as ra  # noqa: E402
from clinical_standards import MODEL_TYPES  # noqa: E402
from compare_candidate import paired  # noqa: E402
from profiling_data import SEVERITY_LABELS, TYPE_LABELS  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
FULL_VAL = os.path.join(ROOT, 'dataset', 'processed_profiler_v2_sev', 'val.csv')
VAL_8 = os.path.join(ROOT, 'dataset', 'processed_profiler_v2_8issues', 'val.csv')
RUN6 = os.path.join(HERE, 'models', 'mindvision_profiler_v2_run6_sev')
COLS8 = [TYPE_LABELS.index(t) for t in MODEL_TYPES]
NS = len(SEVERITY_LABELS)
MOD, SEV = SEVERITY_LABELS.index('Moderate'), SEVERITY_LABELS.index('Severe')


def load_cache(path, n):
    with np.load(path) as z:
        assert len(z['types']) == n, f'{path} does not match the validation file'
        return z['types'], z['severity'], float(z['seconds_per_text'])


def candidate_probabilities(model_dir, texts):
    """Run 9's app-path probabilities on the whole run 6 validation file, all 13 types in TYPE_LABELS order."""
    cache = os.path.join(model_dir, 'validation_probabilities.npz')
    if os.path.exists(cache):
        return load_cache(cache, len(texts))
    an = ra.RiskAnalyzer(model_dir)
    assert an.model is not None and list(an.type_labels) == TYPE_LABELS, f'not a 13-type model: {model_dir}'
    t0, types, sev = time.time(), [], []
    for i, text in enumerate(texts):
        t, s, _ = an._predict(text)
        types.append([t[k] for k in TYPE_LABELS])
        sev.append([s[k] for k in SEVERITY_LABELS])
        if (i + 1) % 1000 == 0:
            print(f'  {i + 1}/{len(texts)} ({(i + 1) / (time.time() - t0):.1f}/s)', flush=True)
    seconds = (time.time() - t0) / len(texts)
    np.savez(cache, types=np.array(types), severity=np.array(sev), seconds_per_text=seconds)
    return np.array(types), np.array(sev), seconds


def macro(n):
    return lambda y, p: f1_score(y, p.argmax(1), average='macro', labels=list(range(n)), zero_division=0)


def type_f1(k):
    return lambda y, p: f1_score(y == k, p.argmax(1) == k, zero_division=0)


def head_cases(sev, dep):
    return (sev.max(1) >= 0.5) & (dep >= 0.15) & (sev.argmax(1) >= MOD)


def compare(yt, ys, ta, tb, sa, sb, dep_a, dep_b, types):
    """The rule's measures for one view (types = the type list the columns of ta/tb follow)."""
    s_idx = types.index('Suicidal risk')
    out = {'type_posts': int(len(yt)), 'severity_posts': int(len(ys)),
           'type_macro_f1': paired(macro(len(types)), yt, ta, tb),
           'type_f1': {t: paired(type_f1(k), yt, ta, tb) for k, t in enumerate(types)},
           'severity_macro_f1': paired(macro(NS), ys, sa, sb),
           'suicidal_risk_auc': paired(lambda y, p: roc_auc_score(y == s_idx, p[:, s_idx]), yt, ta, tb)}
    flag = lambda p: float((p[yt == s_idx, s_idx] >= 0.20).mean())
    out['suicidal_at_20pct'] = {'deployed': round(flag(ta), 4), 'candidate': round(flag(tb), 4)}
    ms, ss = ys >= MOD, ys == SEV
    for key, m in (('head_cases_expert_moderate_or_severe', ms), ('head_cases_expert_severe', ss)):
        out[key] = {'deployed': round(float(head_cases(sa, dep_a)[m].mean()), 4),
                    'candidate': round(float(head_cases(sb, dep_b)[m].mean()), 4), 'posts': int(m.sum())}
    out['type_accuracy'] = {'deployed': round(float((ta.argmax(1) == yt).mean()), 4),
                            'candidate': round(float((tb.argmax(1) == yt).mean()), 4)}
    out['severity_accuracy'] = {'deployed': round(float((sa.argmax(1) == ys).mean()), 4),
                                'candidate': round(float((sb.argmax(1) == ys).mean()), 4)}
    out['severity_f1_per_level'] = {
        name: {SEVERITY_LABELS[i]: round(float(v), 4) for i, v in enumerate(
            f1_score(ys, p.argmax(1), average=None, labels=list(range(NS)), zero_division=0))}
        for name, p in (('deployed', sa), ('candidate', sb))}
    out['severity_recall_per_level'] = {
        name: {SEVERITY_LABELS[i]: round(float(((p.argmax(1) == i) & (ys == i)).sum() / max((ys == i).sum(), 1)), 4)
               for i in range(NS)} for name, p in (('deployed', sa), ('candidate', sb))}
    normal = yt == types.index('Normal')
    out['normal_posts_with_an_issue_at_15pct'] = {
        name: round(float((p[normal][:, [k for k, t in enumerate(types) if t != 'Normal']] >= 0.15).any(1).mean()), 4)
        for name, p in (('deployed', ta), ('candidate', tb))}
    return out


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    full = pd.read_csv(FULL_VAL)
    val8 = pd.read_csv(VAL_8)
    ta_all, sa_all, sec_a = load_cache(os.path.join(RUN6, 'validation_probabilities.npz'), len(full))
    tb_all, sb_all, sec_b = candidate_probabilities(cand_dir, full.text.astype(str).tolist())
    dep13 = TYPE_LABELS.index('Depression')

    # Deciding view: the app's Normal + 8, on run 6's validation posts minus the dropped types
    rows = val8.old_row.values
    assert (full.text.values[rows] == val8.text.values).all(), 'old_row does not point at the same posts'
    tr, sr = val8.type.values >= 0, val8.severity.values >= 0
    ta, tb = ta_all[rows][:, COLS8], tb_all[rows][:, COLS8]
    sa, sb = sa_all[rows], sb_all[rows]
    out = {'candidate': os.path.basename(cand_dir), 'deployed': 'run 6 (Normal + 8 of its 13 outputs)'}
    out.update(compare(val8.type.values[tr], val8.severity.values[sr], ta[tr], tb[tr], sa[sr], sb[sr],
                       ta_all[rows][sr][:, dep13], tb_all[rows][sr][:, dep13], MODEL_TYPES))
    checks = {
        '1 severity macro-F1 better': out['severity_macro_f1']['difference_ci'][0] > 0,
        '2 type macro-F1 not worse': out['type_macro_f1']['difference_ci'][1] >= 0,
        '3 no type clearly worse': all(v['difference_ci'][1] >= 0 for v in out['type_f1'].values()),
        '4 suicidal AUC not worse': out['suicidal_risk_auc']['difference_ci'][1] >= 0,
        '5 suicidal flag share within 1 point': out['suicidal_at_20pct']['candidate'] >= out['suicidal_at_20pct']['deployed'] - 0.01,
        '6a head cases (Moderate/Severe) within 1 point': out['head_cases_expert_moderate_or_severe']['candidate']
            >= out['head_cases_expert_moderate_or_severe']['deployed'] - 0.01,
        '6b head cases (Severe) not lower': out['head_cases_expert_severe']['candidate'] >= out['head_cases_expert_severe']['deployed'],
    }
    out['checks'] = {k: bool(v) for k, v in checks.items()}
    out['keep_candidate'] = bool(all(checks.values()))

    # Reported only: all 13 types on the whole run 6 validation file
    tr, sr = full.type.values >= 0, full.severity.values >= 0
    out['all_13_types_whole_validation'] = compare(full.type.values[tr], full.severity.values[sr], ta_all[tr], tb_all[tr],
                                                   sa_all[sr], sb_all[sr], ta_all[sr][:, dep13], tb_all[sr][:, dep13],
                                                   TYPE_LABELS)
    out['seconds_per_text'] = {'deployed': round(sec_a, 4), 'candidate': round(sec_b, 4),
                               'note': 'not timed back to back (run 6 cached on 3 Dec 2026)'}
    print(json.dumps({k: v for k, v in out.items() if k != 'all_13_types_whole_validation'}, indent=1))
    with open(os.path.join(cand_dir, 'run9_candidate_comparison.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
