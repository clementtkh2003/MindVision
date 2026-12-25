"""
Decides whether the run 5 + run 6 ensemble may replace the deployed model (run 6 alone) for the type profile.

WHAT CHANGES: nothing is trained. The type probabilities become the mean of two existing models' type probabilities:
run 6 (deployed, 128-token windows, models/mindvision_profiler_v2_run6_sev = models/mindvision_profiler_v2) and run 5
(256-token windows, models/mindvision_profiler_v2_run5_len256, trained 2 Dec 2026 on run 4's data). Each model reads
the text its own way (its own overlapping windows, type probabilities averaged over windows); the two 13-type vectors
are averaged, then the app keeps Normal + the 8 issues as it does now (no renormalising). Severity stays run 6's alone,
so the severity results do not change. The suicide review flag and the Depression >= 0.15 gate read the averaged
probabilities. Aim: type accuracy of about 80% (the user's goal of 11 Dec 2026; run 6 alone: 77.2% on validation).

WHAT WAS SEEN BEFORE THIS RULE (stated so the rule is read correctly): on 11 Dec 2026 a scratch analysis of saved
predictions found this pair at 80.57% type accuracy on run 6's validation posts (each model renormalised over Normal +
8 before averaging, a slightly different reading from the one fixed here) and 75.35% on the Hasan & Saquer multi-class
set (6 classes, ADHD left out; run 6 alone 71.27%, run 5 alone 75.27%). The pair was picked as the best of 31
combinations of runs 4, 5, 6, 8 and 9 on those same validation posts, so the validation checks below are NOT a blind
test and its accuracy there is likely a little optimistic. The held-out test split has not been scored for the pair;
its result is the first unseen one.

RULES, written on 11 Dec 2026 before the rule was run:
  Data       run 6's validation posts as the app now reads them: dataset/processed_profiler_v2_8issues/val.csv (2,383
             type posts, 1,661 severity posts; old_row = row in dataset/processed_profiler_v2_sev/val.csv). Run 6's
             probabilities: its cached validation_probabilities.npz (app path). Run 5's: its cached
             validation_probabilities.npz (app path, 256-token windows), made on dataset/processed_profiler_v2/val.csv
             and matched to run 6's posts by exact text. Every one of these posts must be in that file and none in run
             5's training file (dataset/processed_profiler_v2/train.csv), or the rule stops.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of ensemble minus run 6 (compare_candidate.paired).
  Keep the ensemble only if ALL hold:
    1. type accuracy over Normal + 8      the CI lies entirely above 0 (the reason for the change)
    2. type macro-F1 over Normal + 8      the CI does not lie entirely below 0
    3. each type's F1 (one against rest)  for no type does the CI lie entirely below 0
    4. Suicidal risk AUC                  the CI does not lie entirely below 0
    5. suicidal posts at the 20% flag     ensemble >= run 6 - 1 percentage point
    6. cases through the severity head    (run 6's severity; top level Moderate/Severe with probability >= 0.5 and the
                                          averaged Depression >= 0.15, as clinical_standards.build_profile requires)
                                          experts' Moderate or Severe posts: ensemble >= run 6 - 1 point;
                                          experts' Severe posts: ensemble >= run 6 (not lower at all)
  Reported only: Normal posts with an issue at 15%, the same measures over all 13 types on the whole validation file,
  seconds per text (the two models' cached times added; not timed back to back).
  If it is kept: the app learns to read an ensemble folder; the suicide review cut-off is chosen again on the
  validation split; the test split is scored once (ensemble and run 6 on the same 8-issue posts; its type accuracy is
  reported against the 80% goal, not used as a gate); the Hasan & Saquer sets are scored (validate_external.py); both
  are timed back to back (measure_profiler.py) against the 150 ms journal-analysis target of report 4.2.3. It is
  deployed only if the user agrees AND, on the Hasan & Saquer suicidality set, the share of suicidal posts that open a
  case is no more than 1 point below run 6's 93.56% (the gate used for runs 8 and 9).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_ensemble_candidate.py
Options: --member=<dir> replaces run 5 (a dry run with run 6 standing in must give differences of 0);
         --out=<file> writes the result elsewhere (default models/mindvision_profiler_v2_ensemble_run5_run6/
         ensemble_candidate_comparison.json).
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

from clinical_standards import MODEL_TYPES  # noqa: E402
from compare_candidate import paired  # noqa: E402
from compare_run9_candidate import compare, load_cache  # noqa: E402
from profiling_data import TYPE_LABELS  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
DATA = os.path.join(ROOT, 'dataset')
FULL_VAL = os.path.join(DATA, 'processed_profiler_v2_sev', 'val.csv')
VAL_8 = os.path.join(DATA, 'processed_profiler_v2_8issues', 'val.csv')
RUN6 = os.path.join(HERE, 'models', 'mindvision_profiler_v2_run6_sev')
RUN5 = os.path.join(HERE, 'models', 'mindvision_profiler_v2_run5_len256')
OUT_DIR = os.path.join(HERE, 'models', 'mindvision_profiler_v2_ensemble_run5_run6')
COLS8 = [TYPE_LABELS.index(t) for t in MODEL_TYPES]
# The validation file each member's cache was made on, and that member's training file, by cache length
MEMBER_FILES = {8093: ('processed_profiler_v2', 'val.csv', 'train.csv'),
                5227: ('processed_profiler_v2_sev', 'val.csv', 'train.csv')}


def option(name, default):
    for a in sys.argv[1:]:
        if a.startswith(f'--{name}='):
            return a.split('=', 1)[1]
    return default


def member_probabilities(member_dir, full):
    """The member's cached app-path probabilities, in the row order of run 6's whole validation file."""
    with np.load(os.path.join(member_dir, 'validation_probabilities.npz')) as z:
        n = len(z['types'])
    folder, val_name, train_name = MEMBER_FILES[n]
    own_val = pd.read_csv(os.path.join(DATA, folder, val_name))
    types, sev, sec = load_cache(os.path.join(member_dir, 'validation_probabilities.npz'), len(own_val))
    labels = json.load(open(os.path.join(member_dir, 'labels.json'), encoding='utf-8'))['type_labels']
    assert labels == TYPE_LABELS, f'{member_dir}: not the 13 types in TYPE_LABELS order'
    where = {}
    for i, t in enumerate(own_val.text.astype(str)):
        where.setdefault(t, i)
    texts = full.text.astype(str)
    missing = [t for t in texts if t not in where]
    assert not missing, f'{len(missing)} validation posts are not in {folder}/{val_name}'
    train = set(pd.read_csv(os.path.join(DATA, folder, train_name)).text.astype(str))
    seen = int(sum(t in train for t in texts))
    assert seen == 0, f'{seen} validation posts are in {folder}/{train_name}, which {member_dir} was trained on'
    rows = np.array([where[t] for t in texts])
    return types[rows], sev[rows], sec, f'{folder}/{val_name}'


def main():
    member = os.path.abspath(option('member', RUN5))
    out_file = option('out', os.path.join(OUT_DIR, 'ensemble_candidate_comparison.json'))
    full = pd.read_csv(FULL_VAL)
    val8 = pd.read_csv(VAL_8)
    t6, s6, sec6 = load_cache(os.path.join(RUN6, 'validation_probabilities.npz'), len(full))
    tm, _, secm, matched_on = member_probabilities(member, full)
    te = (t6 + tm) / 2                      # the ensemble's 13 type probabilities; severity stays run 6's
    dep13 = TYPE_LABELS.index('Depression')

    rows = val8.old_row.values
    assert (full.text.values[rows] == val8.text.values).all(), 'old_row does not point at the same posts'
    tr, sr = val8.type.values >= 0, val8.severity.values >= 0
    ta, tb = t6[rows][:, COLS8], te[rows][:, COLS8]
    sa = s6[rows]
    out = {'candidate': f'mean of run 6 and {os.path.basename(member)} (type); run 6 (severity)',
           'deployed': 'run 6 (Normal + 8 of its 13 outputs)', 'member_matched_on': matched_on}
    yt = val8.type.values[tr]
    out.update(compare(yt, val8.severity.values[sr], ta[tr], tb[tr], sa[sr], sa[sr],
                       t6[rows][sr][:, dep13], te[rows][sr][:, dep13], MODEL_TYPES))
    out['type_accuracy'] = paired(lambda y, p: float((p.argmax(1) == y).mean()), yt, ta[tr], tb[tr])
    checks = {
        '1 type accuracy better': out['type_accuracy']['difference_ci'][0] > 0,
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
    for k in ('severity_macro_f1', 'severity_accuracy', 'severity_f1_per_level', 'severity_recall_per_level'):
        out.pop(k)                          # the same model on both sides
    out['type_f1_per_type'] = {
        name: {t: round(float(v), 4) for t, v in zip(MODEL_TYPES, f1_score(
            yt, p.argmax(1), average=None, labels=list(range(len(MODEL_TYPES))), zero_division=0))}
        for name, p in (('deployed', ta[tr]), ('candidate', tb[tr]))}

    tr, sr = full.type.values >= 0, full.severity.values >= 0
    whole = compare(full.type.values[tr], full.severity.values[sr], t6[tr], te[tr], s6[sr], s6[sr],
                    t6[sr][:, dep13], te[sr][:, dep13], TYPE_LABELS)
    out['all_13_types_whole_validation'] = {k: v for k, v in whole.items() if not k.startswith('severity')}
    out['seconds_per_text'] = {'deployed': round(sec6, 4), 'candidate': round(sec6 + secm, 4),
                               'note': 'cached times added, not timed back to back'}
    print(json.dumps({k: v for k, v in out.items() if k != 'all_13_types_whole_validation'}, indent=1))
    os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', out_file)


if __name__ == '__main__':
    main()
