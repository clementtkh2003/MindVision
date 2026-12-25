"""
Decides whether run 12 (a type-only model) may replace the type output of the deployed model (run 6).

WHAT CHANGES (one variable): the type output gets its own DistilBERT encoder. Run 12 is trained on the rows of run 6's
data that have a type label (dataset/processed_profiler_v2_sev; 29,540 training rows, which in run 6 already carried
no severity label) with train_profiling_model.py --heads type; the epoch is chosen by type macro-F1 alone. In the app,
severity stays run 6's; only the type probabilities come from run 12 (an ensemble.json folder with run 12 as its only
member and run 6 as its severity_member, models/mindvision_profiler_v2_run12_with_run6). Kept from run 6: 13 type
outputs, 128 tokens, 3 epochs, batch 16, Adam 3e-5 decaying linearly to 0, seed 42, the default loss averaging, and
run 6's balanced type weights: replaying the batches, each type's share of the type training signal moves by at most
0.11 points (Stress 7.21% -> 7.32%), so no weights are given. With 16 type rows per step instead of about 12.5, run 12
takes 5,541 steps against run 6's 7,086; each type post is still seen 3 times.
Aim: type accuracy of about 80% (the user's goal of 11 Dec 2026; run 6: 77.2% on these validation posts), asked for
by the user on 13 Dec 2026 ("a model only for type accuracy"), started without a further plan review at their request.

WHAT WAS SEEN BEFORE THIS RULE: on these validation posts run 6 reads 77.17% of type posts right, run 10 (256 tokens)
79.52%, run 5 79.35%, the run 5 + run 6 mean 79.82%. Run 10 and run 5 failed on cases: their Depression probability
passes the 0.15 gate for fewer depressed posts (run 10: 77.4% -> 61.3% of expert Moderate/Severe posts), so check 6
below matters. Run 11 (a severity-only model) was trained first; its result does not enter this rule. Run 12 itself
has not been trained or seen.

RULES, written on 13 Dec 2026 before run 12 was trained:
  Data       run 6's validation posts as the app now reads them: dataset/processed_profiler_v2_8issues/val.csv (2,383
             type posts, 1,661 severity posts; column old_row = row in dataset/processed_profiler_v2_sev/val.csv), each
             model read the app's way (overlapping 128-token windows, type probabilities averaged), both through
             Normal + 8. Run 6's probabilities are its cached validation_probabilities.npz in
             models/mindvision_profiler_v2_run6_sev; run 12's are computed once and cached in its folder. Severity is
             run 6's for both; the Depression probability that gates a case is each model's own.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of run 12 minus run 6 (compare_candidate.paired).
  Keep run 12 only if ALL hold:
    1. type accuracy over Normal + 8      the CI lies entirely above 0 (the reason for the change)
    2. type macro-F1 over Normal + 8      the CI does not lie entirely below 0
    3. each type's F1 (one against rest)  for no type does the CI lie entirely below 0
    4. Suicidal risk AUC                  the CI does not lie entirely below 0
    5. suicidal posts at the 20% flag     run 12 >= run 6 - 1 percentage point
    6. cases through the severity output  (run 6's top level Moderate/Severe with probability >= 0.5 and the model's
                                          Depression >= 0.15, as clinical_standards.build_profile requires)
                                          experts' Moderate or Severe posts: run 12 >= run 6 - 1 point;
                                          experts' Severe posts: run 12 >= run 6 (not lower at all)
  Reported only: type accuracy by length (<=126, 127-254, >254 tokens), the same measures over all 13 types on the
  whole validation file, Normal posts with an issue at 15%, seconds per text of run 12 alone (not timed back to back).
  If it is kept (post_keep_logs/run_checks.sh in run 12's folder), as for runs 8 and 10: the suicide review cut-off is
  chosen again on the validation split (through the run 12 + run 6 folder); the test split is scored once (8 issues and
  13 types against run 6 on the same posts; type accuracy reported against the 80% goal, not used as a gate); run 6
  and run 12 + run 6 are timed back to back against the 150 ms target of report 4.2.3; the Hasan & Saquer sets are
  scored (validate_external.py _run12). It is deployed only if the user agrees AND, on the Hasan & Saquer suicidality
  set, the share of suicidal posts that open a case is >= 92.56% (run 6's 93.56% minus 1 point, the gate since run 8).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_run12_candidate.py webapp/backend/models/mindvision_profiler_v2_run12_typeonly
Options: --out=<file> writes the result elsewhere (default <candidate_dir>/run12_candidate_comparison.json); a dry run
         with run 6 standing in for run 12 must give differences of 0.
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np
import pandas as pd

from compare_candidate import paired  # noqa: E402
from compare_run9_candidate import COLS8, FULL_VAL, RUN6, VAL_8, candidate_probabilities, compare, load_cache  # noqa: E402
from clinical_standards import MODEL_TYPES  # noqa: E402
from profiling_data import TYPE_LABELS  # noqa: E402

LENGTH_BANDS = (('<=126 tokens', 0, 126), ('127-254 tokens', 127, 254), ('>254 tokens', 255, 10 ** 9))
DROP = ('severity_macro_f1', 'severity_accuracy', 'severity_f1_per_level', 'severity_recall_per_level')


def option(name, default):
    for a in sys.argv[2:]:
        if a.startswith(f'--{name}='):
            return a.split('=', 1)[1]
    return default


def accuracy(y, p):
    return float((p.argmax(1) == y).mean())


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    out_file = option('out', os.path.join(cand_dir, 'run12_candidate_comparison.json'))
    full = pd.read_csv(FULL_VAL)
    val8 = pd.read_csv(VAL_8)
    ta_all, s6_all, sec_a = load_cache(os.path.join(RUN6, 'validation_probabilities.npz'), len(full))
    tb_all, _, sec_b = candidate_probabilities(cand_dir, full.text.astype(str).tolist())
    with open(os.path.join(cand_dir, 'labels.json'), encoding='utf-8') as f:
        meta = json.load(f)
    dep13 = TYPE_LABELS.index('Depression')

    rows = val8.old_row.values
    assert (full.text.values[rows] == val8.text.values).all(), 'old_row does not point at the same posts'
    tr, sr = val8.type.values >= 0, val8.severity.values >= 0
    ta, tb = ta_all[rows][:, COLS8], tb_all[rows][:, COLS8]
    s6 = s6_all[rows]
    yt, ys = val8.type.values[tr], val8.severity.values[sr]
    out = {'candidate': os.path.basename(cand_dir), 'candidate_heads': meta.get('heads', 'both'),
           'candidate_max_len': meta.get('max_len', 128),
           'deployed': 'run 6 (Normal + 8 of its 13 outputs); severity run 6 for both'}
    res = compare(yt, ys, ta[tr], tb[tr], s6[sr], s6[sr], ta_all[rows][sr][:, dep13], tb_all[rows][sr][:, dep13], MODEL_TYPES)
    out.update({k: v for k, v in res.items() if k not in DROP})
    out['type_accuracy'] = paired(accuracy, yt, ta[tr], tb[tr])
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

    # Reported only: by length (tokens counted with run 6's tokenizer, the same DistilBERT vocabulary for both)
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(RUN6)
    n_tok = np.array([len(tok(t, add_special_tokens=False)['input_ids']) for t in val8.text.values[tr].astype(str)])
    out['by_length'] = {}
    for name, lo, hi in LENGTH_BANDS:
        m = (n_tok >= lo) & (n_tok <= hi)
        out['by_length'][name] = {'type_posts': int(m.sum()), 'type_accuracy': {
            'deployed': round(accuracy(yt[m], ta[tr][m]), 4), 'candidate': round(accuracy(yt[m], tb[tr][m]), 4)}}
    tr, sr = full.type.values >= 0, full.severity.values >= 0
    res13 = compare(full.type.values[tr], full.severity.values[sr], ta_all[tr], tb_all[tr], s6_all[sr], s6_all[sr],
                    ta_all[sr][:, dep13], tb_all[sr][:, dep13], TYPE_LABELS)
    out['all_13_types_whole_validation'] = {k: v for k, v in res13.items() if k not in DROP}
    out['seconds_per_text'] = {'deployed': round(sec_a, 4), 'candidate_alone': round(sec_b, 4),
                               'note': 'cached, not timed back to back; in the app run 12 runs in addition to run 6 (severity)'}
    print(json.dumps({k: v for k, v in out.items() if k != 'all_13_types_whole_validation'}, indent=1))
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', out_file)


if __name__ == '__main__':
    main()
