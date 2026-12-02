"""
Checks a per-level correction for the severity head of the deployed profiling model (run 4).

WHY: on the validation split the severity head calls Severe far too often (recall 70%, F1 0.27) and Mild is rare in
training (232 of 4,996 rows), while its validation macro-F1 is 0.387. A fixed offset per level, added to the head's
log-probabilities before the top level is taken, needs no retraining.

RULES, written before any result of this script was seen (3 Dec 2026):
  Data       the validation split only (dataset/processed_profiler_v2/val.csv) and the app-path probabilities cached by
             compare_candidate.py (models/mindvision_profiler_v2/validation_probabilities.npz). Offsets are searched per
             level on a grid from -2.0 to +2.0 in steps of 0.1 (coordinate search, 3 rounds) to maximise macro-F1.
  Held out   the validation rows are split in two halves (seed 1); offsets fitted on one half are measured on the other,
             both ways round.
  "Raise"    the standards engine lets the head raise a depression level only when its top level has probability
             >= 0.5 and the Depression type probability is >= 0.15 (clinical_standards.build_profile). A row "opens a
             case through the head" when that raise is to Moderate or Severe.
  Keep the correction only if, in BOTH held-out halves:
    1. severity macro-F1 is higher than without the correction;
    2. among rows the experts rated Moderate or Severe, the share that opens a case through the head falls by no
       more than 1 percentage point;
    3. among rows the experts rated Severe, that share does not fall at all.
  The final offsets are then fitted on the whole validation split. The test split is scored once afterwards for the
  report (--test); it does not change the decision. The external validation sets are not used.
  Deploying the offsets is a separate, explicit step (not done by this script).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/severity_calibration.py [--test]
Writes models/mindvision_profiler_v2/severity_calibration_check.json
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
from sklearn.metrics import f1_score

from profiling_data import OUT, SEVERITY_LABELS, TYPE_LABELS  # noqa: E402

MODEL = os.path.join(HERE, 'models', 'mindvision_profiler_v2')
D = TYPE_LABELS.index('Depression')
N = len(SEVERITY_LABELS)
RANK = {k: i for i, k in enumerate(SEVERITY_LABELS)}
GRID = np.round(np.arange(-2.0, 2.0001, 0.1), 1)


def corrected(sev, offsets):
    logp = np.log(np.clip(sev, 1e-9, 1)) + offsets
    p = np.exp(logp - logp.max(1, keepdims=True))
    return p / p.sum(1, keepdims=True)


def macro(y, sev):
    return f1_score(y, sev.argmax(1), average='macro', labels=list(range(N)), zero_division=0)


def fit(y, sev):
    off = np.zeros(N)
    for _ in range(3):
        for k in range(N):
            best = (macro(y, corrected(sev, off)), off[k])
            for g in GRID:
                trial = off.copy()
                trial[k] = g
                s = macro(y, corrected(sev, trial))
                if s > best[0] + 1e-9:
                    best = (s, g)
            off[k] = best[1]
    return off


def opens_case(sev, dep_prob):
    """Rows whose head would raise depression to Moderate or Severe in the standards engine."""
    top = sev.argmax(1)
    return (sev.max(1) >= 0.5) & (dep_prob >= 0.15) & (top >= RANK['Moderate'])


def measure(y, sev, dep, offsets):
    after = corrected(sev, offsets)
    mod = y >= RANK['Moderate']
    sevr = y == RANK['Severe']
    return {
        'macro_f1': [round(float(macro(y, sev)), 4), round(float(macro(y, after)), 4)],
        'case_share_expert_moderate_or_severe': [round(float(opens_case(sev, dep)[mod].mean()), 4),
                                                 round(float(opens_case(after, dep)[mod].mean()), 4)],
        'case_share_expert_severe': [round(float(opens_case(sev, dep)[sevr].mean()), 4),
                                     round(float(opens_case(after, dep)[sevr].mean()), 4)],
        'n': int(len(y)), 'n_moderate_or_severe': int(mod.sum()), 'n_severe': int(sevr.sum()),
    }


def passes(m):
    f1_ok = m['macro_f1'][1] > m['macro_f1'][0]
    case_ok = m['case_share_expert_moderate_or_severe'][1] >= m['case_share_expert_moderate_or_severe'][0] - 0.01
    severe_ok = m['case_share_expert_severe'][1] >= m['case_share_expert_severe'][0]
    return {'macro_f1_higher': bool(f1_ok), 'case_share_within_1_point': bool(case_ok), 'severe_case_share_not_lower': bool(severe_ok)}


def test_probabilities():
    """App-path severity and Depression probabilities for the test split's severity rows (cached)."""
    cache = os.path.join(MODEL, 'test_severity_probabilities.npz')
    test = pd.read_csv(os.path.join(OUT, 'test.csv'))
    rows = test[test.severity >= 0]
    if os.path.exists(cache):
        with np.load(cache) as z:
            if len(z['severity']) == len(rows):
                return rows.severity.values, z['severity'], z['depression']
    import risk_analyzer as ra
    an = ra.RiskAnalyzer(MODEL)
    sev, dep = [], []
    for i, text in enumerate(rows.text.astype(str)):
        t, s, _ = an._predict(text)
        sev.append([s[k] for k in SEVERITY_LABELS])
        dep.append(t['Depression'])
        if (i + 1) % 500 == 0:
            print(f'  test {i + 1}/{len(rows)}', flush=True)
    np.savez(cache, severity=np.array(sev), depression=np.array(dep))
    return rows.severity.values, np.array(sev), np.array(dep)


def main():
    val = pd.read_csv(os.path.join(OUT, 'val.csv'))
    z = np.load(os.path.join(MODEL, 'validation_probabilities.npz'))
    m = val.severity.values >= 0
    y, sev, dep = val.severity.values[m], z['severity'][m], z['types'][m][:, D]

    rng = np.random.RandomState(1)
    idx = rng.permutation(len(y))
    halves = (idx[: len(y) // 2], idx[len(y) // 2:])
    out = {'rules': 'see the docstring of severity_calibration.py', 'held_out': []}
    for fit_i, eval_i in (halves, halves[::-1]):
        off = fit(y[fit_i], sev[fit_i])
        meas = measure(y[eval_i], sev[eval_i], dep[eval_i], off)
        out['held_out'].append({'offsets': dict(zip(SEVERITY_LABELS, map(float, off))), **meas, 'checks': passes(meas)})
    keep = all(all(h['checks'].values()) for h in out['held_out'])
    final = fit(y, sev)
    out['final_offsets'] = dict(zip(SEVERITY_LABELS, map(float, final)))
    out['whole_validation_in_sample'] = measure(y, sev, dep, final)
    out['keep'] = bool(keep)
    if '--test' in sys.argv[1:]:
        yt, st, dt = test_probabilities()
        out['test_once_for_the_report'] = measure(yt, st, dt, final)
    print(json.dumps(out, indent=1))
    with open(os.path.join(MODEL, 'severity_calibration_check.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
