"""
Decides whether the severity-rebalanced candidate (run 6) may replace the deployed model (run 4).

WHAT CHANGED (one variable): the severity training data (build_severity_data.py, dataset/processed_profiler_v2_sev):
  - the DepSign training posts rated "moderate" that the 2,500-post cap in profiling_data.py left out (386 after the
    same cleaning and de-duplication, skipping any text already in run 4's files), and
  - two thirds of the DepSign development posts in run 4's validation file (stratified by level, seed 42).
The other third and the DepSeverity validation posts stay as validation; the test file is run 4's, unchanged; the type
rows and the training recipe (3 epochs, batch 16, Adam 3e-5, class weights, 128 tokens) are unchanged. Reason: Moderate
is about half of the validation and test severity rows but a quarter of training, and the head over-calls Severe
(validation F1 0.27; see severity_calibration_check.json). (First version of this rule, commit 7625467, added only the
386 capped posts; revised before any training because so few posts were left after de-duplication.)

RULES, written on 3 Dec 2026 before the candidate was trained:
  Data       the new validation file only (dataset/processed_profiler_v2_sev/val.csv: rows of run 4's validation file
             that neither model trained on), read the app's way (overlapping windows of the model's max_len, type
             probabilities averaged, severity from the most severe window). Run 4's probabilities are its cached
             validation_probabilities.npz rows for the same posts (column old_row).
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of candidate minus run 4.
  Keep the candidate only if ALL hold:
    1. severity macro-F1                  the CI lies entirely above 0
    2. type macro-F1                      the CI does not lie entirely below 0
    3. Suicidal risk AUC                  the CI does not lie entirely below 0
    4. suicidal posts at the 20% flag     (share of Suicidal risk posts with probability >= 0.20)
                                          candidate >= run 4 - 1 percentage point   [the check run 5's rule lacked]
    5. cases through the severity head    (top level Moderate/Severe with probability >= 0.5 and Depression >= 0.15,
                                          as clinical_standards.build_profile requires)
                                          experts' Moderate or Severe posts: candidate >= run 4 - 1 point;
                                          experts' Severe posts: candidate >= run 4 (not lower at all)
  If it is kept: the test split is scored once and the external validation is run (validate_external.py _run6),
  both for the report. It is deployed only if the user agrees AND, on the Hasan & Saquer suicidality set, the
  share of suicidal posts that open a case is no more than 1 point below run 4's 92.56% (stated here in advance;
  these external sets were already used once, for the run 4 / run 5 choice).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_severity_candidate.py webapp/backend/models/mindvision_profiler_v2_run6_sev
Writes <candidate_dir>/severity_candidate_comparison.json (probabilities cached as in compare_candidate.py)
"""
import json
import os
import sys

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np
import pandas as pd
from sklearn.metrics import f1_score, roc_auc_score

from compare_candidate import DEPLOYED, paired, probabilities  # noqa: E402
from profiling_data import OUT, SEVERITY_LABELS, TYPE_LABELS  # noqa: E402

S, D = TYPE_LABELS.index('Suicidal risk'), TYPE_LABELS.index('Depression')
NT, NS = len(TYPE_LABELS), len(SEVERITY_LABELS)
MOD, SEV = SEVERITY_LABELS.index('Moderate'), SEVERITY_LABELS.index('Severe')


def macro(n):
    return lambda y, p: f1_score(y, p.argmax(1), average='macro', labels=list(range(n)), zero_division=0)


def head_cases(sev, dep):
    return (sev.max(1) >= 0.5) & (dep >= 0.15) & (sev.argmax(1) >= MOD)


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    val = pd.read_csv(os.path.join(os.path.dirname(OUT), 'processed_profiler_v2_sev', 'val.csv'))
    old_val = pd.read_csv(os.path.join(OUT, 'val.csv'))
    # Run 4: its cached app-path probabilities for the same posts (the old validation file, same order)
    ta_all, sa_all, sec_a = probabilities(DEPLOYED, old_val.text.astype(str).tolist())
    assert (old_val.text.values[val.old_row.values] == val.text.values).all(), 'old_row does not match'
    ta, sa = ta_all[val.old_row.values], sa_all[val.old_row.values]
    # Candidate: computed on the new validation file (cached in its own folder)
    tb, sb, sec_b = probabilities(cand_dir, val.text.astype(str).tolist())

    tr, sr = val.type.values >= 0, val.severity.values >= 0
    yt, ys = val.type.values[tr], val.severity.values[sr]
    dep_a, dep_b = ta[sr][:, D], tb[sr][:, D]
    ta_t, tb_t, sa_s, sb_s = ta[tr], tb[tr], sa[sr], sb[sr]

    out = {'candidate': os.path.basename(cand_dir), 'deployed': os.path.basename(DEPLOYED),
           'type_posts': int(tr.sum()), 'severity_posts': int(sr.sum()),
           'severity_macro_f1': paired(macro(NS), ys, sa_s, sb_s),
           'type_macro_f1': paired(macro(NT), yt, ta_t, tb_t),
           'suicidal_risk_auc': paired(lambda y, p: roc_auc_score(y == S, p[:, S]), yt, ta_t, tb_t)}
    flag = lambda p: float((p[yt == S, S] >= 0.20).mean())
    out['suicidal_at_20pct'] = {'deployed': round(flag(ta_t), 4), 'candidate': round(flag(tb_t), 4)}
    ms, ss = ys >= MOD, ys == SEV
    out['head_cases_expert_moderate_or_severe'] = {'deployed': round(float(head_cases(sa_s, dep_a)[ms].mean()), 4),
                                                   'candidate': round(float(head_cases(sb_s, dep_b)[ms].mean()), 4)}
    out['head_cases_expert_severe'] = {'deployed': round(float(head_cases(sa_s, dep_a)[ss].mean()), 4),
                                       'candidate': round(float(head_cases(sb_s, dep_b)[ss].mean()), 4)}
    checks = {
        '1 severity macro-F1 better': out['severity_macro_f1']['difference_ci'][0] > 0,
        '2 type macro-F1 not worse': out['type_macro_f1']['difference_ci'][1] >= 0,
        '3 suicidal AUC not worse': out['suicidal_risk_auc']['difference_ci'][1] >= 0,
        '4 suicidal flag share within 1 point': out['suicidal_at_20pct']['candidate'] >= out['suicidal_at_20pct']['deployed'] - 0.01,
        '5a head cases (Moderate/Severe) within 1 point': out['head_cases_expert_moderate_or_severe']['candidate']
            >= out['head_cases_expert_moderate_or_severe']['deployed'] - 0.01,
        '5b head cases (Severe) not lower': out['head_cases_expert_severe']['candidate'] >= out['head_cases_expert_severe']['deployed'],
    }
    out['checks'] = {k: bool(v) for k, v in checks.items()}
    out['keep_candidate'] = bool(all(checks.values()))

    # Reported only, not used to decide
    def per_level(y, p):
        return {SEVERITY_LABELS[i]: round(float(v), 4) for i, v in enumerate(
            f1_score(y, p.argmax(1), average=None, labels=list(range(NS)), zero_division=0))}
    out['severity_f1_per_level'] = {'deployed': per_level(ys, sa_s), 'candidate': per_level(ys, sb_s)}
    out['severity_predicted_counts'] = {'experts': np.bincount(ys, minlength=NS).tolist(),
                                        'deployed': np.bincount(sa_s.argmax(1), minlength=NS).tolist(),
                                        'candidate': np.bincount(sb_s.argmax(1), minlength=NS).tolist()}
    out['type_accuracy'] = {'deployed': round(float((ta_t.argmax(1) == yt).mean()), 4),
                            'candidate': round(float((tb_t.argmax(1) == yt).mean()), 4)}
    out['seconds_per_text'] = {'deployed': round(sec_a, 4), 'candidate': round(sec_b, 4)}
    print(json.dumps(out, indent=1))
    with open(os.path.join(cand_dir, 'severity_candidate_comparison.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
