"""
How far can severity accuracy go on these posts? (18 Dec 2026, after runs 14 and 15; research only, severity is not in
the app.) Three measurements on the validation severity posts, all from cached features (loss_formula_screen.py
features), the test split is not read:

  1. decision rule ceiling  run 6's own severity probabilities (its encoder + saved heads, first 128 tokens; 65.44%)
                            re-decided by adding a per-level offset to the log-probabilities (grid -3..3, step 0.1, for
                            Mild, Moderate and Severe). Fitted on all validation posts (in-sample: an optimistic upper
                            bound for any re-decision of run 6's outputs) and 2-fold (fit on one half, score the other).
  2. learning curve         output layers (weighted cross-entropy, as runs 1-12) trained on 25 / 50 / 75 / 100% of the
                            training posts' features, scored on validation, 3 seeds; a straight line in log(rows) gives
                            the accuracy expected with 2x and 4x the data.
  3. annotator ceiling      DepSign's two annotators agreed with Cohen's kappa 0.686 (Kayalvizhi & Thenmozhi, 2022);
                            raw agreement p_o = kappa (1 - p_e) + p_e, p_e from the validation level shares.
  -> models/loss_formula_study/severity_ceiling.json
Run: webapp/venv/Scripts/python.exe -I webapp/backend/severity_ceiling.py
"""
import itertools
import json
import os
import sys

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from loss_formula_screen import OUT, predict_classes, scores, train_head  # noqa: E402

RUN6 = os.path.join(HERE, 'models', 'mindvision_profiler_v2_run6_sev')
KAPPA_DEPSIGN = 0.686


def best_offsets(logp, y):
    grid = np.round(np.arange(-3, 3.01, 0.1), 2)
    best = (-1, None)
    # coordinate search: three passes over the levels, then a fine full grid around the result is not needed
    off = np.zeros(4)
    for _ in range(3):
        for k in (1, 2, 3):
            for g in grid:
                o = off.copy(); o[k] = g
                a = float(((logp + o).argmax(1) == y).mean())
                if a > best[0]:
                    best = (a, o.copy())
            off = best[1].copy()
    return best


def main():
    z = np.load(os.path.join(OUT, 'features_severity.npz'))
    xtr, ytr, xva, yva = z['train_x'], z['train_y'], z['val_x'], z['val_y']
    h = np.load(os.path.join(RUN6, 'heads.npz'))
    s = np.maximum(xva @ h['pre_W'] + h['pre_b'], 0) @ h['severity_W'] + h['severity_b']
    logp = s - np.log(np.exp(s - s.max(1, keepdims=True)).sum(1, keepdims=True)) - s.max(1, keepdims=True)
    out = {'validation_posts': int(len(yva)), 'level_shares': (np.bincount(yva, minlength=4) / len(yva)).round(4).tolist()}
    out['run6_argmax'] = scores(yva, logp.argmax(1), 4)
    acc_in, off_in = best_offsets(logp, yva)
    out['decision_rule_in_sample'] = {'accuracy': round(acc_in, 4), 'offsets': off_in.round(2).tolist(),
                                      **{k: round(v, 4) for k, v in scores(yva, (logp + off_in).argmax(1), 4).items()}}
    folds = np.random.RandomState(0).permutation(len(yva)) % 2
    pred = np.empty_like(yva)
    for k in (0, 1):
        _, o = best_offsets(logp[folds != k], yva[folds != k])
        pred[folds == k] = (logp[folds == k] + o).argmax(1)
    out['decision_rule_2fold'] = {k: round(v, 4) for k, v in scores(yva, pred, 4).items()}

    rows, accs = [], []
    curve = {}
    for frac in (0.25, 0.5, 0.75, 1.0):
        a = []
        for seed in (1, 2, 3):
            idx = np.random.RandomState(seed).permutation(len(xtr))[:int(frac * len(xtr))]
            m = train_head('ce_weighted', xtr[idx], ytr[idx], 4, seed)
            a.append(scores(yva, predict_classes('ce_weighted', m(xva)), 4))
        curve[f'{int(frac * 100)}%'] = {'rows': int(frac * len(xtr)),
                                        **{k: round(float(np.mean([r[k] for r in a])), 4) for k in a[0]}}
        rows.append(frac * len(xtr)); accs.append(np.mean([r['accuracy'] for r in a]))
        print(f'{frac:.2f}', curve[f'{int(frac * 100)}%'], flush=True)
    slope, icept = np.polyfit(np.log(rows), accs, 1)
    out['learning_curve'] = curve
    out['learning_curve_fit'] = {'accuracy_per_doubling': round(float(slope * np.log(2)), 4),
                                 'expected_with_2x_rows': round(float(icept + slope * np.log(2 * len(xtr))), 4),
                                 'expected_with_4x_rows': round(float(icept + slope * np.log(4 * len(xtr))), 4),
                                 'note': 'frozen run 6 encoder, output layers only; a straight line in log(rows)'}
    shares = np.array(out['level_shares'])
    dep = np.array([shares[0], shares[2], shares[3]]) / (1 - shares[1])     # DepSign has no Mild level
    p_e = float((dep ** 2).sum())
    out['annotator_ceiling'] = {'kappa': KAPPA_DEPSIGN, 'expected_agreement': round(p_e, 4),
                                'raw_agreement': round(KAPPA_DEPSIGN * (1 - p_e) + p_e, 4),
                                'source': 'Kayalvizhi & Thenmozhi (2022), two annotators; p_e from the validation '
                                          'level shares without Mild, both annotators assumed to share them'}
    print(json.dumps(out, indent=1))
    with open(os.path.join(OUT, 'severity_ceiling.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
