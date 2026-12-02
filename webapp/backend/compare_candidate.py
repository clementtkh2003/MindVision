"""
Decides whether a newly trained profiling model replaces the deployed one.

RULES, written before the candidate was trained:
  Data       the validation split only (dataset/processed_profiler_v2/val.csv). The test split and the external
             validation sets are not read here; they are scored once, afterwards, if the candidate is kept.
  Path       both models run as in the app: the whole text in overlapping windows of the model's own max_len, type
             probabilities averaged over the windows, severity from the most severe window. The deployed model's
             published figures use the first 128 tokens only, so its figures here are not the same numbers.
  Keep the candidate only if all three hold (paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of
  candidate minus deployed):
    1. type macro-F1          the CI lies entirely above 0
    2. Suicidal risk AUC      the CI does not lie entirely below 0
    3. severity macro-F1      the CI does not lie entirely below 0
  Also reported, not used to decide: accuracy, top-2, per-type F1, Suicidal risk recall at the deployed cut-off, the
  share of Depression/Suicidal risk mix-ups, results by text length, and the time per text.

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_candidate.py <candidate_dir> [<deployed_dir>]
Writes <candidate_dir>/candidate_comparison.json and validation_probabilities.npz (also cached for the deployed model)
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
from profiling_data import OUT, SEVERITY_LABELS, TYPE_LABELS  # noqa: E402

DEPLOYED = os.path.join(HERE, 'models', 'mindvision_profiler_v2')
S, D = TYPE_LABELS.index('Suicidal risk'), TYPE_LABELS.index('Depression')
RESAMPLES, SEED = 2000, 42


def probabilities(model_dir, texts):
    """App-path probabilities for every text, cached in the model folder."""
    cache = os.path.join(model_dir, 'validation_probabilities.npz')
    if os.path.exists(cache):
        with np.load(cache) as z:
            if len(z['types']) == len(texts):
                return z['types'], z['severity'], float(z['seconds_per_text'])
    an = ra.RiskAnalyzer(model_dir)
    assert an.model is not None, f'no model in {model_dir}'
    print(f'{os.path.basename(model_dir)}: windows of {an.max_len} tokens', flush=True)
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


def paired(metric, y, a, b):
    """metric(y, deployed), metric(y, candidate) and the bootstrap CI of the difference."""
    rng, diffs = np.random.RandomState(SEED), []
    for _ in range(RESAMPLES):
        i = rng.randint(0, len(y), len(y))
        diffs.append(metric(y[i], b[i]) - metric(y[i], a[i]))
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    da, db = metric(y, a), metric(y, b)
    return {'deployed': round(float(da), 4), 'candidate': round(float(db), 4), 'difference': round(float(db - da), 4),
            'difference_ci': [round(float(lo), 4), round(float(hi), 4)]}


def main():
    cand_dir = os.path.abspath(sys.argv[1])
    dep_dir = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else DEPLOYED
    val = pd.read_csv(os.path.join(OUT, 'val.csv'))
    texts = val.text.astype(str).tolist()
    ta, sa, sec_a = probabilities(dep_dir, texts)
    tb, sb, sec_b = probabilities(cand_dir, texts)

    tr, sr = val.type.values >= 0, val.severity.values >= 0
    yt, ys = val.type.values[tr], val.severity.values[sr]
    ta, tb, sa, sb = ta[tr], tb[tr], sa[sr], sb[sr]

    def macro(n):
        return lambda y, p: f1_score(y, p.argmax(1), average='macro', labels=list(range(n)), zero_division=0)

    out = {'candidate': os.path.basename(cand_dir), 'deployed': os.path.basename(dep_dir),
           'type_posts': int(tr.sum()), 'severity_posts': int(sr.sum()),
           'type_macro_f1': paired(macro(len(TYPE_LABELS)), yt, ta, tb),
           'suicidal_risk_auc': paired(lambda y, p: roc_auc_score(y == S, p[:, S]), yt, ta, tb),
           'severity_macro_f1': paired(macro(len(SEVERITY_LABELS)), ys, sa, sb)}
    checks = {'type macro-F1 better': out['type_macro_f1']['difference_ci'][0] > 0,
              'Suicidal risk AUC not worse': out['suicidal_risk_auc']['difference_ci'][1] >= 0,
              'severity macro-F1 not worse': out['severity_macro_f1']['difference_ci'][1] >= 0}
    out['checks'], out['keep_candidate'] = {k: bool(v) for k, v in checks.items()}, bool(all(checks.values()))

    def describe(y, p):
        pred = p.argmax(1)
        top2 = np.argsort(-p, 1)[:, :2]
        return {'accuracy': round(float((pred == y).mean()), 4),
                'top2': round(float((top2 == y[:, None]).any(1).mean()), 4),
                'per_type_f1': {TYPE_LABELS[i]: round(float(v), 4) for i, v in enumerate(
                    f1_score(y, pred, average=None, labels=list(range(len(TYPE_LABELS))), zero_division=0))},
                'suicidal_recall_at_20pct': round(float((p[y == S, S] >= 0.20).mean()), 4),
                'other_types_at_20pct': round(float((p[y != S, S] >= 0.20).mean()), 4),
                'depression_suicidal_mixups': int(((y == D) & (pred == S)).sum() + ((y == S) & (pred == D)).sum())}

    words = pd.Series(texts)[tr].str.split().str.len().values
    out['deployed_details'], out['candidate_details'] = describe(yt, ta), describe(yt, tb)
    out['accuracy_by_words'] = {}
    for name, lo, hi in (('1-20', 0, 20), ('21-80', 20, 80), ('81-160', 80, 160), ('161+', 160, 10 ** 9)):
        m = (words > lo) & (words <= hi)
        out['accuracy_by_words'][name] = {'n': int(m.sum()), 'deployed': round(float((ta[m].argmax(1) == yt[m]).mean()), 4),
                                          'candidate': round(float((tb[m].argmax(1) == yt[m]).mean()), 4)}
    out['seconds_per_text'] = {'deployed': round(sec_a, 4), 'candidate': round(sec_b, 4)}
    print(json.dumps(out, indent=1))
    with open(os.path.join(cand_dir, 'candidate_comparison.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
