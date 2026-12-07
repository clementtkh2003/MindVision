"""
Decides whether the eight run 7 issue models may replace the deployed model (run 6).

WHAT CHANGED: one DistilBERT model per issue (Depression, Anxiety, Stress, Suicidal risk, Substance use, Psychosis,
Bipolar, PTSD) instead of one 13-way model; each gives an independent probability, so several issues can be high at
once. More training data (profiling_data_v3.py: Low et al. 2020 r/depression, r/SuicideWatch, r/anxiety,
r/healthanxiety, r/socialanxiety and 2018 files; Dreaddit's stress labels; posts run 6's caps left out), a label can
be "unknown" where two issues often occur together, and Dreaddit / DepSeverity passages can be positive for both stress
and depression. Same encoder, cleaning, 128-token windows and recipe as run 6. Only the depression model has a
severity output (expert-rated DepSeverity / DepSign posts, as run 6).

RULES, written on 7 Dec 2026 before any of the eight models was trained:
  Posts      run 6's validation posts only (posts_val.csv rows with in_run6 = True: neither system trained on them,
             and both trained on their sources). Labels are posts_val.csv's per-issue labels (1 / 0; -1 = unknown is
             left out for that issue). Both systems read the app's way (overlapping 128-token windows, probability
             averaged over windows, severity from the most severe window). Run 6 = the deployed model's 13-way
             probability of the same type.
  Cut-offs   Each issue's cut-off is cross-fitted: the posts are split into two halves (stratified by group, seed 42);
             the cut-off that gives the best F1 on one half is applied to the other half (grid 0.01 .. 0.99), for
             both systems alike. Suicidal risk is also cut with the best F2 the same way.
  Paired bootstrap over posts, 2,000 resamples, seed 42, 95% CI of (run 7 minus run 6).
  Keep run 7 only if ALL hold:
    1. issue macro-F1 (mean of the eight per-issue F1s)      the CI lies entirely above 0
    2. each issue's F1                                       no issue's CI lies entirely below 0
    3. which-issue macro-F1 (posts whose run 6 type is one of the eight; the issue with the highest probability)
                                                             the CI does not lie entirely below 0
    4. depression severity macro-F1 (posts with an expert depression level)
                                                             the CI does not lie entirely below 0
    5. suicidal risk                                         AUC: the CI does not lie entirely below 0, and
                                                             recall at the cross-fitted F2 cut-off >= run 6 - 1 point
    6. cases through the severity output (top level Moderate/Severe with probability >= 0.5 and depression >= 0.15,
       as clinical_standards.build_profile requires; run 7: the depression model's presence and severity)
                                                             experts' Moderate or Severe posts: >= run 6 - 1 point;
                                                             experts' Severe posts: >= run 6 (not lower at all)
  Reported, not deciding: per-issue AUC and cut-offs; the same scores on the new validation posts (sources only run 7
  trained on); Normal posts with any issue at or above its cut-off; how many issues each post shows; time per
  journal for both systems, one text at a time, back to back (the user decides whether the speed is acceptable).
  If it is kept: each issue's app cut-off is chosen on the whole validation split, the test split is scored once and
  the external validation is run, all for the report. It is deployed only if the user agrees AND, on the Hasan &
  Saquer suicidality set, the share of suicidal posts that open a case is at least run 6's 93.56% minus 1 point.

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/compare_issue_models.py
      (--run6-only computes and caches run 6's probabilities, so it need not run while the models train)
Writes webapp/backend/models/mindvision_issue_models_v3/issue_models_comparison.json
"""
import hashlib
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

from profiling_data_v3 import ISSUES, OUT as DATA_DIR, SEVERITY_LABELS, SLUG  # noqa: E402

DEPLOYED = os.path.join(HERE, 'models', 'mindvision_profiler_v2')
RUN7 = os.path.join(HERE, 'models', 'mindvision_issue_models_v3')
RESAMPLES, SEED = 2000, 42
GRID = np.round(np.arange(0.01, 1.0, 0.01), 2)
MOD, SEV = SEVERITY_LABELS.index('Moderate'), SEVERITY_LABELS.index('Severe')


def _digest(texts):
    return hashlib.md5('\n'.join(texts).encode('utf-8')).hexdigest()


def run6_probabilities(texts):
    """Deployed model, app path: 13-way type probabilities and severity, cached by the texts' digest."""
    cache = os.path.join(RUN7, 'run6_val_probabilities.npz')
    digest = _digest(texts)
    if os.path.exists(cache):
        with np.load(cache) as z:
            if str(z['digest']) == digest:
                return z['types'], z['severity'], list(z['type_labels'])
    import risk_analyzer as ra
    an = ra.RiskAnalyzer(DEPLOYED)
    assert an.model is not None, 'deployed model did not load'
    t0, types, sev = time.time(), [], []
    for i, t in enumerate(texts):
        tp, sp, _ = an._predict(t)
        types.append([tp[k] for k in an.type_labels])
        sev.append([sp[k] for k in SEVERITY_LABELS])
        if (i + 1) % 1000 == 0:
            print(f'  run 6: {i + 1}/{len(texts)} ({(i + 1) / (time.time() - t0):.1f}/s)', flush=True)
    os.makedirs(RUN7, exist_ok=True)
    np.savez(cache, types=np.array(types), severity=np.array(sev), type_labels=np.array(an.type_labels), digest=digest)
    return np.array(types), np.array(sev), list(an.type_labels)


def run7_probabilities(texts):
    cache = os.path.join(RUN7, 'run7_val_probabilities.npz')
    digest = _digest(texts)
    if os.path.exists(cache):
        with np.load(cache) as z:
            if str(z['digest']) == digest:
                return z['P'], z['S']
    from issue_models import IssueModels
    m = IssueModels(RUN7)
    P, S, _ = m.predict_many(texts, log_every=1)
    np.savez(cache, P=P, S=S, digest=digest)
    return P, S


def f_beta(y, pred, beta=1.0, w=None):
    w = np.ones(len(y)) if w is None else w
    tp = (w * (y & pred)).sum()
    fp = (w * (~y & pred)).sum()
    fn = (w * (y & ~pred)).sum()
    b2 = beta * beta
    den = (1 + b2) * tp + b2 * fn + fp
    return float((1 + b2) * tp / den) if den else 0.0


def cross_fit(y, score, half, beta=1.0):
    """Predictions where each half is cut at the threshold that is best on the other half; and those thresholds."""
    pred, cuts = np.zeros(len(y), bool), []
    for h in (0, 1):
        other = half != h
        best = max(GRID, key=lambda t: (f_beta(y[other], score[other] >= t, beta), -abs(t - 0.5)))
        pred[half == h] = score[half == h] >= best
        cuts.append(float(best))
    return pred, cuts


def halves(groups):
    rng = np.random.RandomState(SEED)
    half = np.zeros(len(groups), int)
    for g in np.unique(groups):
        idx = np.where(groups == g)[0]
        rng.shuffle(idx)
        half[idx[len(idx) // 2:]] = 1
    return half


def boot(stat, n):
    """stat(weights) for the real data and 2,000 multinomial resamples of the n posts."""
    rng = np.random.RandomState(SEED)
    real = stat(np.ones(n))
    draws = np.array([stat(np.bincount(rng.randint(0, n, n), minlength=n).astype(float)) for _ in range(RESAMPLES)])
    return real, draws


def paired(stat_a, stat_b, n):
    """Run 6 value, run 7 value, difference and its 95% CI (same resamples for both)."""
    a, da = boot(stat_a, n)
    b, db = boot(stat_b, n)
    lo, hi = np.percentile(db - da, [2.5, 97.5])
    return {'run6': round(float(a), 4), 'run7': round(float(b), 4), 'difference': round(float(b - a), 4),
            'difference_ci': [round(float(lo), 4), round(float(hi), 4)]}


def weighted_macro_f1(y, pred, labels, w):
    return float(np.mean([f_beta(y == c, pred == c, 1.0, w) for c in labels]))


def weighted_auc(y, s, w):
    keep = w > 0
    return roc_auc_score(y[keep], s[keep], sample_weight=w[keep]) if len(set(y[keep])) == 2 else 0.5


def main():
    posts = pd.read_csv(os.path.join(DATA_DIR, 'posts_val.csv'))
    shared = posts[posts.in_run6].reset_index(drop=True)
    texts = shared.text.astype(str).tolist()
    types6, sev6, labels6 = run6_probabilities(texts)
    if '--run6-only' in sys.argv:
        print(f'run 6 probabilities cached for {len(texts)} posts')
        return
    P, S = run7_probabilities(texts)
    n = len(shared)
    half = halves(shared.group.values)
    A = np.stack([types6[:, labels6.index(i)] for i in ISSUES], 1)      # run 6, same issues
    out = {'posts': n, 'issues': ISSUES, 'per_issue': {}}

    preds_a, preds_b = {}, {}
    for j, issue in enumerate(ISSUES):
        lab = shared[SLUG[issue]].values
        m = lab >= 0
        y = lab == 1
        pa, ca = cross_fit(y[m], A[m, j], half[m])
        pb, cb = cross_fit(y[m], P[m, j], half[m])
        full_a, full_b = np.zeros(n, bool), np.zeros(n, bool)
        full_a[m], full_b[m] = pa, pb
        preds_a[issue], preds_b[issue] = (m, y, full_a), (m, y, full_b)
        out['per_issue'][issue] = {
            'posts': int(m.sum()), 'positives': int((y & m).sum()),
            'f1': paired(lambda w, m=m, y=y, p=full_a: f_beta(y[m], p[m], 1.0, w[m]),
                         lambda w, m=m, y=y, p=full_b: f_beta(y[m], p[m], 1.0, w[m]), n),
            'auc': {'run6': round(float(roc_auc_score(y[m], A[m, j])), 4), 'run7': round(float(roc_auc_score(y[m], P[m, j])), 4)},
            'cutoffs_by_half': {'run6': ca, 'run7': cb},
        }

    def issue_macro(preds):
        return lambda w: float(np.mean([f_beta(y[m], p[m], 1.0, w[m]) for m, y, p in preds.values()]))
    out['issue_macro_f1'] = paired(issue_macro(preds_a), issue_macro(preds_b), n)

    # Which issue: posts whose run 6 type is one of the eight, highest probability among the eight
    wm = shared.run6_type.isin(ISSUES).values
    yt = np.array([ISSUES.index(t) if t in ISSUES else -1 for t in shared.run6_type])
    labels = list(range(len(ISSUES)))
    out['which_issue_macro_f1'] = paired(
        lambda w: weighted_macro_f1(yt[wm], A[wm].argmax(1), labels, w[wm]),
        lambda w: weighted_macro_f1(yt[wm], P[wm].argmax(1), labels, w[wm]), n)
    out['which_issue_accuracy'] = {'run6': round(float((A[wm].argmax(1) == yt[wm]).mean()), 4),
                                   'run7': round(float((P[wm].argmax(1) == yt[wm]).mean()), 4), 'posts': int(wm.sum())}

    # Depression severity
    sm = shared.dep_severity.values >= 0
    ys = shared.dep_severity.values
    out['depression_severity_macro_f1'] = paired(
        lambda w: weighted_macro_f1(ys[sm], sev6[sm].argmax(1), list(range(4)), w[sm]),
        lambda w: weighted_macro_f1(ys[sm], S[sm].argmax(1), list(range(4)), w[sm]), n)
    out['depression_severity_posts'] = int(sm.sum())

    # Suicidal risk
    j = ISSUES.index('Suicidal risk')
    m, y, _ = preds_a['Suicidal risk']
    out['suicidal_auc'] = paired(lambda w: weighted_auc(y[m], A[m, j], w[m]), lambda w: weighted_auc(y[m], P[m, j], w[m]), n)
    f2a, cut2a = cross_fit(y[m], A[m, j], half[m], beta=2.0)
    f2b, cut2b = cross_fit(y[m], P[m, j], half[m], beta=2.0)
    ym = y[m]
    out['suicidal_recall_at_f2_cutoff'] = {'run6': round(float(f2a[ym].mean()), 4), 'run7': round(float(f2b[ym].mean()), 4),
                                           'run6_precision': round(float(ym[f2a].mean()), 4) if f2a.any() else None,
                                           'run7_precision': round(float(ym[f2b].mean()), 4) if f2b.any() else None,
                                           'cutoffs_by_half': {'run6': cut2a, 'run7': cut2b}}

    # Cases through the severity output
    d = ISSUES.index('Depression')
    cases_a = (sev6.max(1) >= 0.5) & (A[:, d] >= 0.15) & (sev6.argmax(1) >= MOD)
    s_ok = ~np.isnan(S).any(1)
    cases_b = s_ok & (np.nan_to_num(S).max(1) >= 0.5) & (P[:, d] >= 0.15) & (np.nan_to_num(S).argmax(1) >= MOD)
    ms, ss = sm & (ys >= MOD), sm & (ys == SEV)
    out['cases_expert_moderate_or_severe'] = {'run6': round(float(cases_a[ms].mean()), 4), 'run7': round(float(cases_b[ms].mean()), 4), 'posts': int(ms.sum())}
    out['cases_expert_severe'] = {'run6': round(float(cases_a[ss].mean()), 4), 'run7': round(float(cases_b[ss].mean()), 4), 'posts': int(ss.sum())}

    ci = lambda k: out[k]['difference_ci']
    checks = {
        '1 issue macro-F1 better': ci('issue_macro_f1')[0] > 0,
        '2 no issue clearly worse': all(v['f1']['difference_ci'][1] >= 0 for v in out['per_issue'].values()),
        '3 which-issue macro-F1 not worse': ci('which_issue_macro_f1')[1] >= 0,
        '4 depression severity not worse': ci('depression_severity_macro_f1')[1] >= 0,
        '5a suicidal AUC not worse': ci('suicidal_auc')[1] >= 0,
        '5b suicidal recall within 1 point': out['suicidal_recall_at_f2_cutoff']['run7'] >= out['suicidal_recall_at_f2_cutoff']['run6'] - 0.01,
        '6a cases (Moderate/Severe) within 1 point': out['cases_expert_moderate_or_severe']['run7'] >= out['cases_expert_moderate_or_severe']['run6'] - 0.01,
        '6b cases (Severe) not lower': out['cases_expert_severe']['run7'] >= out['cases_expert_severe']['run6'],
    }
    out['checks'] = {k: bool(v) for k, v in checks.items()}
    out['keep_run7'] = bool(all(checks.values()))

    # ---- Reported only ----
    normal = (shared.group == 'Normal').values
    any_a = np.zeros(n, bool)
    any_b = np.zeros(n, bool)
    for issue in ISSUES:
        any_a |= preds_a[issue][2]
        any_b |= preds_b[issue][2]
    out['normal_posts_with_any_issue'] = {'run6': round(float(any_a[normal].mean()), 4), 'run7': round(float(any_b[normal].mean()), 4), 'posts': int(normal.sum())}
    count_b = sum(preds_b[i][2].astype(int) for i in ISSUES)
    out['run7_issues_per_post'] = {str(k): int(v) for k, v in zip(*np.unique(count_b, return_counts=True))}

    new = posts[~posts.in_run6].reset_index(drop=True)
    if '--skip-new' not in sys.argv and len(new):
        cache = os.path.join(RUN7, 'run7_newval_probabilities.npz')
        digest = _digest(new.text.astype(str).tolist())
        if os.path.exists(cache) and str(np.load(cache)['digest']) == digest:
            PN = np.load(cache)['P']
        else:
            from issue_models import IssueModels
            PN, _, _ = IssueModels(RUN7).predict_many(new.text.astype(str).tolist())
            np.savez(cache, P=PN, digest=digest)
        hn = halves(new.group.values)
        out['new_val_posts'] = {'posts': len(new), 'per_issue_f1_run7': {}}
        for j, issue in enumerate(ISSUES):
            lab = new[SLUG[issue]].values
            m, y = lab >= 0, lab == 1
            if y[m].any():
                p, _ = cross_fit(y[m], PN[m, j], hn[m])
                out['new_val_posts']['per_issue_f1_run7'][issue] = round(f_beta(y[m], p), 4)

    if '--skip-speed' not in sys.argv:
        import risk_analyzer as ra
        from issue_models import IssueModels
        sample = texts[:300]
        an = ra.RiskAnalyzer(DEPLOYED)
        t0 = time.time()
        for t in sample:
            an._predict(t)
        t6 = (time.time() - t0) / len(sample)
        m7 = IssueModels(RUN7)
        t0 = time.time()
        for t in sample:
            m7.predict(t)
        t7 = (time.time() - t0) / len(sample)
        out['seconds_per_journal'] = {'run6': round(t6, 4), 'run7': round(t7, 4), 'texts': len(sample)}

    print(json.dumps(out, indent=1))
    with open(os.path.join(RUN7, 'issue_models_comparison.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
