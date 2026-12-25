"""
Decides whether run 10 (run 6's data and recipe read at 256 tokens) may replace the deployed model (run 6).

WHAT CHANGES (one variable): the model reads 256 tokens instead of 128 (train_profiling_model.py --max-len 256; the
app's windows follow labels.json max_len, 32 tokens shared between windows as before). Everything else is run 6's: its
data (dataset/processed_profiler_v2_sev, 13 type outputs), 3 epochs, batch 16, Adam 3e-5 decaying linearly to 0, the
same class weights (Mild capped at 5), the default loss averaging (--loss-norm weights, as runs 1-8), seed 42.
Aim: type accuracy of about 80% (the user's goal of 11 Dec 2026; run 6: 77.2% on these validation posts, 77.57% on
the test split's 8-issue posts) and better severity on long posts.

WHAT WAS SEEN BEFORE THIS RULE (stated so the rule is read correctly): run 5 (2 Dec 2026) made the same change on run
4's data. On run 4's validation file (dataset/processed_profiler_v2/val.csv, app path), run 4 -> run 5 by length in
tokens: type accuracy <=126 tokens 73.8% -> 73.6%, 127-254 80.4% -> 83.6%, >254 76.2% -> 81.7%; severity accuracy
56.2% -> 59.4%, 41.1% -> 53.4%, 34.6% -> 46.5% (macro-F1 0.42 -> 0.46, 0.29 -> 0.37, 0.23 -> 0.30). Run 5 alone reads
79.35% of run 6's validation type posts right (Normal + 8). But run 5 also lost suicidal posts on the Hasan & Saquer
suicidality set (cases opened 92.56% -> 89.65%; Suicidal risk probability >= 15% 87.4% -> 84.9%) although its
validation flag share was the same as run 6's (87.96%), so the validation checks below cannot rule that out; the
deployment gate on the Hasan set (below) is what guards it. Run 10 itself has not been trained or seen.

RULES, written on 12 Dec 2026 before run 10 was trained:
  Data       run 6's validation posts as the app now reads them: dataset/processed_profiler_v2_8issues/val.csv (run 6's
             validation file minus the 4 dropped types: 2,383 type posts, 1,661 severity posts; column old_row = row in
             dataset/processed_profiler_v2_sev/val.csv), each model read the app's way (overlapping windows of its own
             max_len, type probabilities averaged, severity from the most severe window), both through Normal + 8.
             Run 6's probabilities are its cached validation_probabilities.npz in models/mindvision_profiler_v2_run6_sev
             (same weights as the deployed model); run 10's are computed once and cached in its folder.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of run 10 minus run 6 (compare_candidate.paired).
  Keep run 10 only if ALL hold:
    1. type accuracy over Normal + 8      the CI lies entirely above 0 (the reason for the change)
    2. type macro-F1 over Normal + 8      the CI does not lie entirely below 0
    3. each type's F1 (one against rest)  for no type does the CI lie entirely below 0
    4. severity macro-F1                  the CI does not lie entirely below 0
    5. Suicidal risk AUC                  the CI does not lie entirely below 0
    6. suicidal posts at the 20% flag     run 10 >= run 6 - 1 percentage point
    7. cases through the severity head    (top level Moderate/Severe with probability >= 0.5 and Depression >= 0.15,
                                          as clinical_standards.build_profile requires)
                                          experts' Moderate or Severe posts: run 10 >= run 6 - 1 point;
                                          experts' Severe posts: run 10 >= run 6 (not lower at all)
  Reported only: severity accuracy and F1 per level, type accuracy and severity macro-F1 by length (<=126, 127-254,
  >254 tokens), the same measures over all 13 types on the whole validation file, Normal posts with an issue at 15%,
  seconds per text (not timed back to back).
  If it is kept, as for run 8: the suicide review cut-off is chosen again on the validation split; the test split is
  scored once (run 10 against run 6 on the same posts, 8 issues and 13 types; its type accuracy is reported against
  the 80% goal, not used as a gate); the Hasan & Saquer sets are scored (validate_external.py _run10); run 10 and run 6
  are timed back to back (measure_profiler.py) against the 150 ms journal-analysis target of report 4.2.3. It is
  deployed only if the user agrees AND, on the Hasan & Saquer suicidality set, the share of suicidal posts that open a
  case is no more than 1 point below run 6's 93.56% (>= 92.56%, the gate used for runs 8 and 9 and the ensemble).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_run10_candidate.py webapp/backend/models/mindvision_profiler_v2_run10_len256_sev
Options: --out=<file> writes the result elsewhere (default <candidate_dir>/run10_candidate_comparison.json); a dry run
         with run 6 standing in for run 10 must give differences of 0.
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
from compare_run9_candidate import (COLS8, FULL_VAL, RUN6, VAL_8, candidate_probabilities, compare,  # noqa: E402
                                    load_cache, macro)
from clinical_standards import MODEL_TYPES  # noqa: E402
from profiling_data import SEVERITY_LABELS, TYPE_LABELS  # noqa: E402

LENGTH_BANDS = (('<=126 tokens', 0, 126), ('127-254 tokens', 127, 254), ('>254 tokens', 255, 10 ** 9))


def option(name, default):
    for a in sys.argv[2:]:
        if a.startswith(f'--{name}='):
            return a.split('=', 1)[1]
    return default


def accuracy(y, p):
    return float((p.argmax(1) == y).mean())


def by_length(yt, ys, tr_tok, sr_tok, ta, tb, sa, sb):
    out = {}
    for name, lo, hi in LENGTH_BANDS:
        mt, ms = (tr_tok >= lo) & (tr_tok <= hi), (sr_tok >= lo) & (sr_tok <= hi)
        out[name] = {
            'type_posts': int(mt.sum()),
            'type_accuracy': {'deployed': round(accuracy(yt[mt], ta[mt]), 4), 'candidate': round(accuracy(yt[mt], tb[mt]), 4)},
            'severity_posts': int(ms.sum()),
            'severity_macro_f1': {'deployed': round(macro(len(SEVERITY_LABELS))(ys[ms], sa[ms]), 4),
                                  'candidate': round(macro(len(SEVERITY_LABELS))(ys[ms], sb[ms]), 4)},
            'severity_accuracy': {'deployed': round(accuracy(ys[ms], sa[ms]), 4), 'candidate': round(accuracy(ys[ms], sb[ms]), 4)}}
    return out


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    out_file = option('out', os.path.join(cand_dir, 'run10_candidate_comparison.json'))
    full = pd.read_csv(FULL_VAL)
    val8 = pd.read_csv(VAL_8)
    ta_all, sa_all, sec_a = load_cache(os.path.join(RUN6, 'validation_probabilities.npz'), len(full))
    tb_all, sb_all, sec_b = candidate_probabilities(cand_dir, full.text.astype(str).tolist())
    with open(os.path.join(cand_dir, 'labels.json'), encoding='utf-8') as f:
        cand_len = json.load(f).get('max_len', 128)
    dep13 = TYPE_LABELS.index('Depression')

    # Deciding view: the app's Normal + 8, on run 6's validation posts minus the dropped types
    rows = val8.old_row.values
    assert (full.text.values[rows] == val8.text.values).all(), 'old_row does not point at the same posts'
    tr, sr = val8.type.values >= 0, val8.severity.values >= 0
    ta, tb = ta_all[rows][:, COLS8], tb_all[rows][:, COLS8]
    sa, sb = sa_all[rows], sb_all[rows]
    yt, ys = val8.type.values[tr], val8.severity.values[sr]
    out = {'candidate': os.path.basename(cand_dir), 'candidate_max_len': cand_len,
           'deployed': 'run 6 (Normal + 8 of its 13 outputs, 128 tokens)'}
    out.update(compare(yt, ys, ta[tr], tb[tr], sa[sr], sb[sr], ta_all[rows][sr][:, dep13], tb_all[rows][sr][:, dep13],
                       MODEL_TYPES))
    out['type_accuracy'] = paired(accuracy, yt, ta[tr], tb[tr])
    checks = {
        '1 type accuracy better': out['type_accuracy']['difference_ci'][0] > 0,
        '2 type macro-F1 not worse': out['type_macro_f1']['difference_ci'][1] >= 0,
        '3 no type clearly worse': all(v['difference_ci'][1] >= 0 for v in out['type_f1'].values()),
        '4 severity macro-F1 not worse': out['severity_macro_f1']['difference_ci'][1] >= 0,
        '5 suicidal AUC not worse': out['suicidal_risk_auc']['difference_ci'][1] >= 0,
        '6 suicidal flag share within 1 point': out['suicidal_at_20pct']['candidate'] >= out['suicidal_at_20pct']['deployed'] - 0.01,
        '7a head cases (Moderate/Severe) within 1 point': out['head_cases_expert_moderate_or_severe']['candidate']
            >= out['head_cases_expert_moderate_or_severe']['deployed'] - 0.01,
        '7b head cases (Severe) not lower': out['head_cases_expert_severe']['candidate'] >= out['head_cases_expert_severe']['deployed'],
    }
    out['checks'] = {k: bool(v) for k, v in checks.items()}
    out['keep_candidate'] = bool(all(checks.values()))

    # Reported only: by length (tokens counted with run 6's tokenizer, the same DistilBERT vocabulary for both)
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(RUN6)
    n_tok = np.array([len(tok(t, add_special_tokens=False)['input_ids']) for t in val8.text.astype(str)])
    out['by_length'] = by_length(yt, ys, n_tok[tr], n_tok[sr], ta[tr], tb[tr], sa[sr], sb[sr])

    # Reported only: all 13 types on the whole run 6 validation file
    tr, sr = full.type.values >= 0, full.severity.values >= 0
    out['all_13_types_whole_validation'] = compare(full.type.values[tr], full.severity.values[sr], ta_all[tr], tb_all[tr],
                                                   sa_all[sr], sb_all[sr], ta_all[sr][:, dep13], tb_all[sr][:, dep13],
                                                   TYPE_LABELS)
    out['seconds_per_text'] = {'deployed': round(sec_a, 4), 'candidate': round(sec_b, 4),
                               'note': 'not timed back to back (run 6 cached on 3 Dec 2026)'}
    print(json.dumps({k: v for k, v in out.items() if k != 'all_13_types_whole_validation'}, indent=1))
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', out_file)


if __name__ == '__main__':
    main()
