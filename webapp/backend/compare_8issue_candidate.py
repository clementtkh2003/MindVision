"""
Decides whether the 8-issue model (run 8) may replace the deployed model (run 6).

WHAT CHANGED: MindVision profiles 8 issues since 8 Dec 2026 (clinical_standards.ISSUES). Run 8 is run 6's recipe
(one DistilBERT encoder, type head + severity head, 3 epochs, batch 16, Adam 3e-5, class weights, 128 tokens) on
run 6's own splits with the posts of the 4 dropped types left out (build_8issue_data.py,
dataset/processed_profiler_v2_8issues). Its type head has 9 outputs (Normal + 8 issues) instead of 13.
Run 6 is scored the way the app now uses it: its 13 probabilities with the 4 dropped types removed
(risk_analyzer keeps MODEL_TYPES only), so "which type" is the highest of its Normal + 8 probabilities.

RULES, written on 8 Dec 2026 before run 8 was trained:
  Data       dataset/processed_profiler_v2_8issues/val.csv (run 6's validation posts minus the dropped types:
             2,383 type posts, 1,661 severity posts), read the app's way (overlapping windows of the model's max_len,
             type probabilities averaged, severity from the most severe window). Run 6's probabilities are its cached
             validation_probabilities.npz in models/mindvision_profiler_v2_run6_sev (same weights as the deployed
             model), rows old_row.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of run 8 minus run 6 (compare_candidate.paired).
  Keep run 8 only if ALL hold:
    1. type macro-F1 over Normal + 8      the CI does not lie entirely below 0
    2. each type's F1 (one against rest,  for no type does the CI lie entirely below 0
       from the highest probability)
    3. severity macro-F1                  the CI does not lie entirely below 0
    4. Suicidal risk AUC                  the CI does not lie entirely below 0
    5. suicidal posts at the 20% flag     (share of Suicidal risk posts with probability >= 0.20)
                                          run 8 >= run 6 - 1 percentage point
    6. cases through the severity head    (top level Moderate/Severe with probability >= 0.5 and Depression >= 0.15,
                                          as clinical_standards.build_profile requires)
                                          experts' Moderate or Severe posts: run 8 >= run 6 - 1 point;
                                          experts' Severe posts: run 8 >= run 6 (not lower at all)
  Why "not worse" rather than "better": the reason for run 8 is the 8-issue scope the user chose, not a gain.
  If it is kept: the suicide review cut-off is chosen again on the validation split (choose_suicide_cutoff.py), the
  test split is scored once and the external validation is run (validate_external.py _run8), both for the report.
  It is deployed only if the user agrees AND, on the Hasan & Saquer suicidality set, the share of suicidal posts that
  open a case is no more than 1 point below run 6's 93.56% (stated here in advance).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_8issue_candidate.py webapp/backend/models/mindvision_profiler_v2_run8_8issues
Writes <candidate_dir>/8issue_candidate_comparison.json; run 8's probabilities are cached in its folder.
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
DATA = os.path.join(ROOT, 'dataset', 'processed_profiler_v2_8issues')
RUN6 = os.path.join(HERE, 'models', 'mindvision_profiler_v2_run6_sev')
NT, NS = len(MODEL_TYPES), len(SEVERITY_LABELS)
S, D = MODEL_TYPES.index('Suicidal risk'), MODEL_TYPES.index('Depression')
MOD, SEV = SEVERITY_LABELS.index('Moderate'), SEVERITY_LABELS.index('Severe')


def run6_probabilities(old_rows, n_old):
    """Run 6's cached app-path probabilities on its validation file, Normal + 8 columns, for the kept rows."""
    with np.load(os.path.join(RUN6, 'validation_probabilities.npz')) as z:
        types, sev, sec = z['types'], z['severity'], float(z['seconds_per_text'])
    assert len(types) == n_old, 'run 6 cache does not match its validation file'
    cols = [TYPE_LABELS.index(t) for t in MODEL_TYPES]
    return types[old_rows][:, cols], sev[old_rows], sec


def run8_probabilities(model_dir, texts):
    cache = os.path.join(model_dir, 'validation_probabilities.npz')
    if os.path.exists(cache):
        with np.load(cache) as z:
            if len(z['types']) == len(texts):
                return z['types'], z['severity'], float(z['seconds_per_text'])
    an = ra.RiskAnalyzer(model_dir)
    assert an.model is not None and list(an.type_labels) == MODEL_TYPES, f'not an 8-issue model: {model_dir}'
    t0, types, sev = time.time(), [], []
    for i, text in enumerate(texts):
        t, s, _ = an._predict(text)
        types.append([t[k] for k in MODEL_TYPES])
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


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    val = pd.read_csv(os.path.join(DATA, 'val.csv'))
    n_old = len(pd.read_csv(os.path.join(ROOT, 'dataset', 'processed_profiler_v2_sev', 'val.csv')))
    ta, sa, sec_a = run6_probabilities(val.old_row.values, n_old)
    tb, sb, sec_b = run8_probabilities(cand_dir, val.text.astype(str).tolist())

    tr, sr = val.type.values >= 0, val.severity.values >= 0
    yt, ys = val.type.values[tr], val.severity.values[sr]
    ta_t, tb_t, sa_s, sb_s = ta[tr], tb[tr], sa[sr], sb[sr]
    dep_a, dep_b = ta[sr][:, D], tb[sr][:, D]

    out = {'candidate': os.path.basename(cand_dir), 'deployed': 'run 6 (Normal + 8 of its 13 outputs)',
           'type_posts': int(tr.sum()), 'severity_posts': int(sr.sum()),
           'type_macro_f1': paired(macro(NT), yt, ta_t, tb_t),
           'type_f1': {t: paired(type_f1(k), yt, ta_t, tb_t) for k, t in enumerate(MODEL_TYPES)},
           'severity_macro_f1': paired(macro(NS), ys, sa_s, sb_s),
           'suicidal_risk_auc': paired(lambda y, p: roc_auc_score(y == S, p[:, S]), yt, ta_t, tb_t)}
    flag = lambda p: float((p[yt == S, S] >= 0.20).mean())
    out['suicidal_at_20pct'] = {'deployed': round(flag(ta_t), 4), 'candidate': round(flag(tb_t), 4)}
    ms, ss = ys >= MOD, ys == SEV
    out['head_cases_expert_moderate_or_severe'] = {'deployed': round(float(head_cases(sa_s, dep_a)[ms].mean()), 4),
                                                   'candidate': round(float(head_cases(sb_s, dep_b)[ms].mean()), 4),
                                                   'posts': int(ms.sum())}
    out['head_cases_expert_severe'] = {'deployed': round(float(head_cases(sa_s, dep_a)[ss].mean()), 4),
                                       'candidate': round(float(head_cases(sb_s, dep_b)[ss].mean()), 4),
                                       'posts': int(ss.sum())}
    checks = {
        '1 type macro-F1 not worse': out['type_macro_f1']['difference_ci'][1] >= 0,
        '2 no type clearly worse': all(v['difference_ci'][1] >= 0 for v in out['type_f1'].values()),
        '3 severity macro-F1 not worse': out['severity_macro_f1']['difference_ci'][1] >= 0,
        '4 suicidal AUC not worse': out['suicidal_risk_auc']['difference_ci'][1] >= 0,
        '5 suicidal flag share within 1 point': out['suicidal_at_20pct']['candidate'] >= out['suicidal_at_20pct']['deployed'] - 0.01,
        '6a head cases (Moderate/Severe) within 1 point': out['head_cases_expert_moderate_or_severe']['candidate']
            >= out['head_cases_expert_moderate_or_severe']['deployed'] - 0.01,
        '6b head cases (Severe) not lower': out['head_cases_expert_severe']['candidate'] >= out['head_cases_expert_severe']['deployed'],
    }
    out['checks'] = {k: bool(v) for k, v in checks.items()}
    out['keep_candidate'] = bool(all(checks.values()))

    # Reported only, not used to decide
    out['type_accuracy'] = {'deployed': round(float((ta_t.argmax(1) == yt).mean()), 4),
                            'candidate': round(float((tb_t.argmax(1) == yt).mean()), 4)}
    out['severity_accuracy'] = {'deployed': round(float((sa_s.argmax(1) == ys).mean()), 4),
                                'candidate': round(float((sb_s.argmax(1) == ys).mean()), 4)}
    out['severity_f1_per_level'] = {
        name: {SEVERITY_LABELS[i]: round(float(v), 4) for i, v in enumerate(
            f1_score(ys, p.argmax(1), average=None, labels=list(range(NS)), zero_division=0))}
        for name, p in (('deployed', sa_s), ('candidate', sb_s))}
    normal = yt == MODEL_TYPES.index('Normal')
    out['normal_posts_with_an_issue_at_15pct'] = {
        name: round(float((p[normal][:, 1:] >= 0.15).any(1).mean()), 4) for name, p in (('deployed', ta_t), ('candidate', tb_t))}
    out['seconds_per_text'] = {'deployed': round(sec_a, 4), 'candidate': round(sec_b, 4),
                               'note': 'not timed back to back (run 6 cached on 3 Dec 2026)'}
    print(json.dumps(out, indent=1))
    with open(os.path.join(cand_dir, '8issue_candidate_comparison.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
