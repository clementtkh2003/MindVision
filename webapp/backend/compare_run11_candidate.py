"""
Decides whether run 11 (a severity-only model) may replace the severity output of the deployed model (run 6).

WHAT CHANGES (one variable): severity gets its own DistilBERT encoder. Run 11 is trained on the rows of run 6's data
that have a severity label (dataset/processed_profiler_v2_sev; 8,248 training rows, which in run 6 already carried no
type label) with train_profiling_model.py --heads severity, and the epoch is chosen by severity macro-F1 alone. In
the app, type probabilities stay run 6's; only the severity comes from run 11 (an ensemble.json folder with run 6 as
its only member and run 11 as its severity_member, models/mindvision_profiler_v2_run11_with_run6). Kept from run 6:
128 tokens, 3 epochs, batch 16, Adam 3e-5 decaying linearly to 0, seed 42, the default loss averaging (--loss-norm
weights). The class weights are set so that each level gets the share of the severity training signal it had in run
6 (replaying run 6's batches: Minimal 38.83%, Mild 6.85%, Moderate 35.06%, Severe 19.25%): run 6's own weights on
severity-only batches would give 30.6 / 12.7 / 30.1 / 26.6%, close to run 9's full weights, which lowered severity
macro-F1. The weights that give run 6's shares on run 11's batches are 0.5519, 1.9289, 0.6717, 1.4033
(--severity-weights). With 16 severity rows per step instead of about 3.5, run 11 takes 1,548 steps against run 6's
7,086; each severity post is still seen 3 times.
Aim: better severity (the user's goal of 11 Dec 2026 was 80% severity accuracy; the best of 31 teams in the DepSign
shared task reached 67.1%, so 80% is not expected).

WHAT WAS SEEN BEFORE THIS RULE: run 6's severity output is the best of runs 4, 5, 6, 9 and 10 on these validation
posts (macro-F1 0.527, accuracy 64.4%; run 10 0.524 / 61.5%, run 9 0.472 / 54.7%, run 5 0.477 / 56.2%, run 4
0.431 / 50.3%); pairing any of them with another run's type output does not change severity (13 Dec 2026, scratch
reading). The old 3-level model reads 42.8% of them right (macro-F1 0.253). Run 11 itself has not been trained or
seen. In run 6's training data the type rows and the severity rows are different posts.

RULES, written on 13 Dec 2026 before run 11 was trained:
  Data       run 6's validation severity posts as the app reads them: the 1,661 severity posts of
             dataset/processed_profiler_v2_8issues/val.csv (column old_row = row in dataset/processed_profiler_v2_sev/
             val.csv), each model read the app's way (overlapping windows of 128 tokens, severity from the most severe
             window). Run 6's probabilities are its cached validation_probabilities.npz in
             models/mindvision_profiler_v2_run6_sev (same weights as the deployed model); run 11's are computed once and
             cached in its folder. The Depression probability that gates a case comes from run 6 for both, because run
             11 adds no type output.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of run 11 minus run 6 (compare_candidate.paired).
  Keep run 11 only if ALL hold:
    1. severity macro-F1                  the CI lies entirely above 0 (the reason for the change)
    2. severity accuracy                  the CI does not lie entirely below 0
    3. cases through the severity output  (top level Moderate/Severe with probability >= 0.5 and Depression >= 0.15,
                                          as clinical_standards.build_profile requires)
                                          experts' Moderate or Severe posts: run 11 >= run 6 - 1 percentage point
    4. the same for experts' Severe posts run 11 >= run 6 (not lower at all)
  Type accuracy, type F1, the Suicidal risk AUC and the 20% flag do not change (run 6's type output) and are not
  checked. Reported only: F1, recall and predicted share per level; cases opened for posts the experts rated Minimal;
  severity macro-F1 and accuracy by length (<=126, 127-254, >254 tokens) and by source (DepSign dev, DepSeverity);
  seconds per text of run 11 alone (not timed back to back; in the app it runs as well as run 6).
  If it is kept (post_keep_logs/run_checks.sh in run 11's folder): the test split is scored once through the
  run 6 + run 11 folder (8 issues; type equals run 6's, severity against run 6's 64.59% / macro-F1 50.02%, DepSign
  official against 64.01% / 53.78%); run 6 and run 6 + run 11 are timed back to back (measure_profiler.py) against
  the 150 ms journal-analysis target of report 4.2.3; the Hasan & Saquer sets are scored (validate_external.py
  _run11), because a severity raise can open a case. The suicide review cut-off is not chosen again: it reads only
  run 6's type output (the deployed suicide_review_cutoff.json, 0.20, is copied into the run 6 + run 11 folder). It
  is deployed only if the user agrees AND, on the Hasan & Saquer suicidality set, the share of suicidal posts that
  open a case is no more than 1 point below run 6's 93.56% (>= 92.56%, the gate used since run 8).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_run11_candidate.py webapp/backend/models/mindvision_profiler_v2_run11_sevonly
Options: --out=<file> writes the result elsewhere (default <candidate_dir>/run11_candidate_comparison.json); a dry run
         with run 6 standing in for run 11 must give differences of 0.
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np
import pandas as pd
from sklearn.metrics import f1_score

from compare_candidate import paired  # noqa: E402
from compare_run9_candidate import (FULL_VAL, MOD, NS, RUN6, SEV, VAL_8, candidate_probabilities,  # noqa: E402
                                    head_cases, load_cache, macro)
from profiling_data import SEVERITY_LABELS, TYPE_LABELS  # noqa: E402

LENGTH_BANDS = (('<=126 tokens', 0, 126), ('127-254 tokens', 127, 254), ('>254 tokens', 255, 10 ** 9))


def option(name, default):
    for a in sys.argv[2:]:
        if a.startswith(f'--{name}='):
            return a.split('=', 1)[1]
    return default


def accuracy(y, p):
    return float((p.argmax(1) == y).mean())


def both(fn, ys, sa, sb, m=None):
    m = np.ones(len(ys), bool) if m is None else m
    return {'deployed': round(fn(ys[m], sa[m]), 4), 'candidate': round(fn(ys[m], sb[m]), 4), 'posts': int(m.sum())}


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    out_file = option('out', os.path.join(cand_dir, 'run11_candidate_comparison.json'))
    full = pd.read_csv(FULL_VAL)
    val8 = pd.read_csv(VAL_8)
    ta_all, sa_all, sec_a = load_cache(os.path.join(RUN6, 'validation_probabilities.npz'), len(full))
    _, sb_all, sec_b = candidate_probabilities(cand_dir, full.text.astype(str).tolist())
    with open(os.path.join(cand_dir, 'labels.json'), encoding='utf-8') as f:
        meta = json.load(f)

    rows = val8.old_row.values
    assert (full.text.values[rows] == val8.text.values).all(), 'old_row does not point at the same posts'
    sr = val8.severity.values >= 0
    ys = val8.severity.values[sr]
    sa, sb = sa_all[rows][sr], sb_all[rows][sr]
    dep = ta_all[rows][sr][:, TYPE_LABELS.index('Depression')]          # run 6's, for both
    out = {'candidate': os.path.basename(cand_dir), 'candidate_heads': meta.get('heads', 'both'),
           'candidate_severity_weights': meta.get('severity_weights'), 'candidate_max_len': meta.get('max_len', 128),
           'deployed': 'run 6 (its severity output; type output run 6 for both)', 'severity_posts': int(len(ys))}
    out['severity_macro_f1'] = paired(macro(NS), ys, sa, sb)
    out['severity_accuracy'] = paired(accuracy, ys, sa, sb)
    hc_a, hc_b = head_cases(sa, dep), head_cases(sb, dep)
    for key, m in (('head_cases_expert_moderate_or_severe', ys >= MOD), ('head_cases_expert_severe', ys == SEV),
                   ('cases_on_expert_minimal_posts', ys == 0)):
        out[key] = {'deployed': round(float(hc_a[m].mean()), 4), 'candidate': round(float(hc_b[m].mean()), 4),
                    'posts': int(m.sum())}
    checks = {
        '1 severity macro-F1 better': out['severity_macro_f1']['difference_ci'][0] > 0,
        '2 severity accuracy not worse': out['severity_accuracy']['difference_ci'][1] >= 0,
        '3 head cases (Moderate/Severe) within 1 point': out['head_cases_expert_moderate_or_severe']['candidate']
            >= out['head_cases_expert_moderate_or_severe']['deployed'] - 0.01,
        '4 head cases (Severe) not lower': out['head_cases_expert_severe']['candidate'] >= out['head_cases_expert_severe']['deployed'],
    }
    out['checks'] = {k: bool(v) for k, v in checks.items()}
    out['keep_candidate'] = bool(all(checks.values()))

    # Reported only
    labels = list(range(NS))
    for name, p in (('deployed', sa), ('candidate', sb)):
        pred = p.argmax(1)
        out.setdefault('f1_per_level', {})[name] = dict(zip(SEVERITY_LABELS, [round(float(v), 4) for v in f1_score(
            ys, pred, average=None, labels=labels, zero_division=0)]))
        out.setdefault('recall_per_level', {})[name] = {SEVERITY_LABELS[k]: round(float((pred[ys == k] == k).mean()), 4)
                                                        for k in labels}
        out.setdefault('predicted_share', {})[name] = {SEVERITY_LABELS[k]: round(float((pred == k).mean()), 4) for k in labels}
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(RUN6)
    n_tok = np.array([len(tok(t, add_special_tokens=False)['input_ids']) for t in val8.text.values[sr].astype(str)])
    out['by_length'] = {name: {'macro_f1': both(macro(NS), ys, sa, sb, (n_tok >= lo) & (n_tok <= hi)),
                               'accuracy': both(accuracy, ys, sa, sb, (n_tok >= lo) & (n_tok <= hi))}
                        for name, lo, hi in LENGTH_BANDS}
    src = val8.source.values[sr]
    out['by_source'] = {s: {'macro_f1': both(macro(NS), ys, sa, sb, src == s), 'accuracy': both(accuracy, ys, sa, sb, src == s)}
                        for s in sorted(set(src))}
    out['seconds_per_text'] = {'deployed': round(sec_a, 4), 'candidate_alone': round(sec_b, 4),
                               'note': 'cached, not timed back to back; in the app run 11 runs in addition to run 6'}
    print(json.dumps(out, indent=1))
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', out_file)


if __name__ == '__main__':
    main()
