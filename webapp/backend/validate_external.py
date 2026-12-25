"""
External validation of a profiling model on the Hasan & Saquer (2025) sets, which were not used for training.
Run external_overlap.py first. It writes the posts left after removing training overlap.

RULES, written before any result was seen (do not change them after looking at scores; do not retrain on these sets):
  Input        title and body joined, through RiskAnalyzer.analyze_journal (the path the app uses). Text is cut at the
               app's 10,000 characters.
  Multi-class  Hasan & Saquer (2025): Control=Normal, adhd=ADHD, anxiety=Anxiety, bipolar=Bipolar,
               depression=Depression, cptsd=PTSD (related, not identical), schizophrenia=Psychosis.
               Main figure: macro-F1 of the most likely type over these classes. Also accuracy, top-2 and accuracy when
               the choice is limited to these types. Control posts that open a triage case are false alarms.
  Suicidality  Hasan & Saquer (2025): AUC of the Suicidal risk probability, and recall/precision of each detector.
               The detector that matters is "opens a case".
  Intervals    95% Wilson for shares, 1,000 bootstrap resamples for macro-F1 and AUC.
  8 issues     Added 8 Dec 2026, before any 8-issue model was scored here: only the types the app profiles are read
               (clinical_standards.MODEL_TYPES, Normal + 8 issues; a 13-output model is read through those 9, as the app
               does). Hasan classes whose type is no longer profiled (ADHD) are left out of the multi-class figures and
               described under 'left_out'.
  Candidate    --model=<dir> scores a model that is not deployed, with the suicide review cut-off chosen for it on its own
               validation split (script_options.apply_suicide_cutoff).
  Cases        Since 13 Dec 2026 (severity removed, the user's choice) a journal opens a triage case only for crisis
               wording or a Suicidal risk probability at or above the cut-off (risk_analyzer.triage_decision). A post's
               case is computed here from its saved columns (crisis, p_Suicidal risk) and the cut-off in use, so the
               saved predictions of earlier runs are re-scored the same way (--rescore). Earlier results counted a
               case from the rules engine's tier, which no longer exists. Since 19 Dec 2026 (the user's choice) the
               warning wording of every type (warning_wording.py) also opens a case: its Severe groups count as crisis
               wording, its Moderate groups open a case like the flag. The wording is checked here again on each
               post's text (title and body joined, cut as for the model), so --rescore scores any run's saved
               probabilities under the current rule; the 'crisis' detector then means the current crisis wording.
  Removed      On 13 Dec 2026 CounselChat and SAD (not used for testing since 10 Dec 2026; SAD also had a severity
               correlation) were taken out of this script, as were the tiers. The version that scored them is in
               D:\\Project Development\\MindVision_archive_20261202\\severity_removal_20261213\\code_before.

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/validate_external.py [TAG] [--resume] [--model=<dir>]
Writes <model>/external_validation<TAG>.json (default model: models/mindvision_profiler_v2; --out=<file> another name
or path) and, next to the data, predictions without the text (predictions_<set><TAG>.csv). --rescore scores saved
predictions of that tag again with the current rules and stops rather than predict. --resume (with the same tag) reuses
the predictions of sets an interrupted run finished, if they are newer than the model's heads.npz.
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
from sklearn.metrics import classification_report, f1_score, roc_auc_score

from clinical_standards import MODEL_TYPES  # noqa: E402
from profiling_data import ROOT  # noqa: E402
from risk_analyzer import RiskAnalyzer, detect_crisis_language  # noqa: E402
from warning_wording import detect_warning_wording  # noqa: E402
from script_options import apply_suicide_cutoff, model_dir, option  # noqa: E402

BASE = os.path.join(ROOT, 'Testing Dataset', 'External validation')
MODEL_DIR = model_dir()
MAX_CHARS = 10000
_ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
TAG = _ARGS[0] if _ARGS else ''
RESCORE = '--rescore' in sys.argv[1:]
RESUME = RESCORE or '--resume' in sys.argv[1:]
OUT_JSON = os.path.join(MODEL_DIR, option('out', f'external_validation{TAG}.json'))
REUSED = []
HASAN = {'control': 'Normal', 'adhd': 'ADHD', 'anxiety': 'Anxiety', 'bipolar': 'Bipolar', 'depression': 'Depression',
         'cptsd': 'PTSD', 'schizophrenia': 'Psychosis'}


def joined(title, body):
    title, body = str(title or '').strip(), str(body or '').strip()
    if not title:
        return body
    return (title + ('' if title[-1] in '.?!' else '.') + ' ' + body).strip()


def share(hits, n):
    """Share with its 95% Wilson interval."""
    if not n:
        return None
    p, z = hits / n, 1.96
    mid, half = p + z * z / (2 * n), z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return {'share': round(p, 4), 'ci': [round((mid - half) / (1 + z * z / n), 4), round((mid + half) / (1 + z * z / n), 4)], 'n': int(n)}


def boot(fn, n, reps=1000):
    rng = np.random.default_rng(42)
    v = []
    for _ in range(reps):
        i = rng.integers(0, n, n)
        try:
            v.append(fn(i))
        except ValueError:
            pass
    return [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)]


def predict(analyzer, T, name, df):
    path = os.path.join(BASE, 'clean', f'predictions_{name}{TAG}.csv')
    if RESUME and os.path.exists(path) and os.path.getmtime(path) > max(os.path.getmtime(f) for f in analyzer.heads_files):
        res = pd.read_csv(path, keep_default_na=False, dtype={'label': str})
        if len(res) == len(df):
            print(f'  {name}: reusing {os.path.basename(path)}', flush=True)
            REUSED.append(name)
            return res, int(sum(len(joined(a, b)) > MAX_CHARS for a, b in zip(df.title, df.body)))
    assert not RESCORE, f'--rescore: no reusable predictions for {name}{TAG}'
    out, t0, cut = [], time.time(), 0
    for i, (title, body) in enumerate(zip(df.title, df.body)):
        text = joined(title, body)
        cut += len(text) > MAX_CHARS
        r = analyzer.analyze_journal(text[:MAX_CHARS])
        p = r['type_probabilities'] or {t: 0.0 for t in T}
        out.append({**{f'p_{t}': round(p[t], 5) for t in T}, 'crisis': r['crisis_flag'], 'level': r['level'] or '',
                    'words': len(text.split())})
        if (i + 1) % 1000 == 0:
            print(f'  {name}: {i + 1}/{len(df)} ({(i + 1) / (time.time() - t0):.1f}/s)', flush=True)
    res = pd.concat([df.drop(columns=['title', 'body']).reset_index(drop=True), pd.DataFrame(out)], axis=1)
    res.to_csv(path, index=False)
    return res, cut


def opens_case(res, cutoff, df):
    """The app's rule (risk_analyzer.triage_decision): crisis wording (including the Severe warning groups), Suicidal
    risk at or above the cut-off, or a type's warning sign (the Moderate groups). The wording is read from the text."""
    crisis, sign = [], []
    for title, body in zip(df.title, df.body):
        text = joined(title, body)[:MAX_CHARS]
        w = detect_warning_wording(text)
        crisis.append(bool(detect_crisis_language(text)) or any(x['level'] == 'Severe' for x in w))
        sign.append(any(x['level'] == 'Moderate' for x in w))
    crisis, sign = np.array(crisis), np.array(sign)
    flag = pd.to_numeric(res['p_Suicidal risk']).values >= cutoff
    if 'level' in res and not RESCORE and not REUSED:   # fresh predictions: must agree with what the app decided
        assert ((res.level != '').values == (crisis | flag | sign)).all(), 'case rule differs from risk_analyzer'
    return crisis, flag | sign, crisis | flag | sign, flag, sign


def ranked(res, T):
    P = res[[f'p_{t}' for t in T]].values.astype(float)
    return P, np.array(T)[P.argmax(1)], [set(np.array(T)[np.argsort(-row)[:2]]) for row in P]


def main():
    an = RiskAnalyzer(MODEL_DIR)
    assert an.model is not None, 'trained model not found'
    T = [t for t in an.type_labels if t in MODEL_TYPES]
    cut_used = apply_suicide_cutoff(MODEL_DIR)
    print(f'model {MODEL_DIR}, {len(T)} types read, suicide review cut-off {cut_used}', flush=True)
    load = lambda n: pd.read_csv(os.path.join(BASE, 'clean', f'{n}.csv'), keep_default_na=False, dtype={'label': str})
    out = {'model_version': an.model_version, 'model_dir': MODEL_DIR, 'types_read': T, 'suicide_review_cutoff': cut_used,
           'case_rule': 'crisis wording, Suicidal risk >= cut-off or a warning sign of a type (since 19 Dec 2026)',
           'heads_sha256': '+'.join(hashlib.sha256(open(f, 'rb').read()).hexdigest()[:16] for f in an.heads_files),
           'overlap': json.load(open(os.path.join(BASE, 'overlap_report.json'), encoding='utf-8'))['sets']}
    started = time.time()

    res, cut = predict(an, T, 'hasan_suicidality', load('hasan_suicidality'))
    P, top, _ = ranked(res, T)
    y = (res.label == 'suicidal').values
    ps = P[:, T.index('Suicidal risk')]
    crisis, _, case, flag, sign = opens_case(res, cut_used, load('hasan_suicidality'))
    detectors = {'most likely type is Suicidal risk': top == 'Suicidal risk',
                 'crisis wording': crisis,
                 f'suicide review flag (Suicidal risk >= {cut_used})': flag,
                 'warning sign of a type (Moderate wording)': sign,
                 'opens a case (crisis wording, the flag or a warning sign)': case}
    su = {'n': len(res), 'suicidal': int(y.sum()), 'cut_at_10000': int(cut), 'median_words': float(res.words.median()),
          'auc': round(float(roc_auc_score(y, ps)), 4), 'auc_ci': boot(lambda i: roc_auc_score(y[i], ps[i]), len(y)),
          'detectors': {k: {'recall': share(int((d & y).sum()), int(y.sum())), 'precision': share(int((d & y).sum()), int(d.sum())),
                            'false_alarm_rate': share(int((d & ~y).sum()), int((~y).sum()))} for k, d in detectors.items()},
          'suicidal_read_as': pd.Series(top[y]).value_counts(normalize=True).round(3).head(6).to_dict(),
          'non_suicidal_read_as': pd.Series(top[~y]).value_counts(normalize=True).round(3).head(6).to_dict()}
    out['hasan_suicidality'] = su
    print('[Suicidality]', json.dumps(su), flush=True)

    res, cut = predict(an, T, 'hasan_multiclass', load('hasan_multiclass'))
    P, top, top2 = ranked(res, T)
    _, _, case, _, _ = opens_case(res, cut_used, load('hasan_multiclass'))
    true = res.label.map(HASAN).values
    classes = [c for c in HASAN.values() if c in T]
    left_out = {c: {'n': int((true == c).sum()), 'read_as': pd.Series(top[true == c]).value_counts(normalize=True).round(3).head(5).to_dict(),
                    'opens_case': share(int(case[true == c].sum()), int((true == c).sum()))}
                for c in HASAN.values() if c not in T}
    keep = np.isin(true, classes)
    res, P, top, true, case = res[keep].reset_index(drop=True), P[keep], top[keep], true[keep], case[keep]
    top2 = [t for t, k in zip(top2, keep) if k]
    idx = [T.index(c) for c in classes]
    top_c = np.array(classes)[P[:, idx].argmax(1)]
    f1 = lambda i: f1_score(true[i], top[i], labels=classes, average='macro', zero_division=0)
    rep = classification_report(true, top, labels=classes, output_dict=True, zero_division=0)
    ctl = true == 'Normal'
    mc = {'n': len(res), 'cut_at_10000': int(cut), 'median_words': float(res.words.median()),
          'macro_f1': round(float(f1(np.arange(len(true)))), 4), 'macro_f1_ci': boot(f1, len(true)),
          'accuracy': share(int((top == true).sum()), len(true)),
          'top2': share(sum(t in s for t, s in zip(true, top2)), len(true)),
          f'choice_of_{len(classes)}': {'accuracy': share(int((top_c == true).sum()), len(true)),
                                        'macro_f1': round(float(f1_score(true, top_c, labels=classes, average='macro')), 4)},
          'per_class': {c: {**{k: round(rep[c][k], 4) for k in ('precision', 'recall', 'f1-score')}, 'n': int(rep[c]['support']),
                            'recall_ci': share(int(((top == c) & (true == c)).sum()), int((true == c).sum()))['ci'],
                            'read_as': pd.Series(top[true == c]).value_counts(normalize=True).round(3).head(5).to_dict(),
                            'opens_case': share(int(case[true == c].sum()), int((true == c).sum()))} for c in classes},
          'control_false_alarm': share(int(case[ctl].sum()), int(ctl.sum())),
          'disorder_opens_case': share(int(case[~ctl].sum()), int((~ctl).sum())),
          'classes': classes, 'left_out': left_out}
    out['hasan_multiclass'] = mc
    print('[Multi-class]', json.dumps(mc), flush=True)

    out['minutes'] = round((time.time() - started) / 60, 1)
    if REUSED:
        out['reused_predictions'] = REUSED      # 'minutes' then covers only the sets predicted in this run
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', OUT_JSON, out['minutes'], 'minutes')


if __name__ == '__main__':
    main()
