"""
External validation of the deployed profiling model on datasets that were not used for training.
Run external_overlap.py first. It writes the posts left after removing training overlap.

RULES, written before any result was seen (do not change them after looking at scores; do not retrain on these sets):
  Input        title and body joined, through RiskAnalyzer.analyze_journal (the path the app uses), no questionnaires
               and no demographics. Text is cut at the app's 10,000 characters.
  Multi-class  Hasan & Saquer (2025): Control=Normal, adhd=ADHD, anxiety=Anxiety, bipolar=Bipolar,
               depression=Depression, cptsd=PTSD (related, not identical), schizophrenia=Psychosis.
               Main figure: macro-F1 of the most likely of all 13 types over these 7 classes. Also accuracy, top-2,
               share of posts where the true type is profiled, and accuracy when the choice is limited to the 7 types.
               Control posts with tier Moderate or higher are false alarms (they would open a triage case).
  Suicidality  Hasan & Saquer (2025): AUC of the Suicidal risk probability, and recall/precision of each detector.
               The detector that matters is "opens triage" (tier Moderate or Severe).
  CounselChat  depression=Depression, anxiety=Anxiety, trauma=PTSD. Recall only where n >= 25; smaller mapped topics
               are listed as counts. Other topics have no matching type and are only described.
  SAD          is_stressor=1 should be Stress; also the share read as anything but Normal. is_stressor=0 should be
               Normal. Single sentences, so much shorter than a journal. Severity: Spearman correlation between the
               raters' average severity and the model's risk index (exploratory).
  Intervals    95% Wilson for shares, 1,000 bootstrap resamples for macro-F1 and AUC.
  8 issues     Added 8 Dec 2026, before any 8-issue model was scored here: only the types the app profiles are read
               (clinical_standards.MODEL_TYPES, Normal + 8 issues; a 13-output model is read through those 9, as the app
               does). Hasan classes whose type is no longer profiled (ADHD) are left out of the multi-class figures and
               described under 'left_out'; CounselChat topics whose type is not profiled are only counted.
  Candidate    --model=<dir> scores a model that is not deployed, with the suicide review cut-off chosen for it on its own
               validation split (script_options.apply_suicide_cutoff).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/validate_external.py [TAG] [--resume] [--model=<dir>]
Writes <model>/external_validation<TAG>.json (default model: models/mindvision_profiler_v2; --out=<file> another name
or path). --rescore scores saved predictions of that tag again with the current rules and stops rather than predict. and, next to the data, predictions without the text.
An optional tag keeps an earlier result: validate_external.py _after_suicide_review. --resume (with the same tag) reuses
the predictions of sets an interrupted run finished, if they are newer than the model's heads.npz. The run without a tag is the one
made before the suicide review rule; that rule was added because of it, so the suicidality set is not an independent
check of the rule.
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
from risk_analyzer import RiskAnalyzer  # noqa: E402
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
COUNSEL = {'depression': 'Depression', 'anxiety': 'Anxiety', 'trauma': 'PTSD', 'stress': 'Stress',
           'substance-abuse': 'Substance use', 'addiction': 'Substance use', 'eating-disorders': 'Eating disorder',
           'self-harm': 'Suicidal risk'}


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
    if RESUME and os.path.exists(path) and os.path.getmtime(path) > os.path.getmtime(os.path.join(MODEL_DIR, 'heads.npz')):
        res = pd.read_csv(path, keep_default_na=False, dtype={'label': str})
        if len(res) == len(df):
            print(f'  {name}: reusing {os.path.basename(path)} from the interrupted run', flush=True)
            REUSED.append(name)
            return res, int(sum(len(joined(a, b)) > MAX_CHARS for a, b in zip(df.title, df.body)))
    assert not RESCORE, f'--rescore: no reusable predictions for {name}{TAG}'
    out, t0, cut = [], time.time(), 0
    for i, (title, body) in enumerate(zip(df.title, df.body)):
        text = joined(title, body)
        cut += len(text) > MAX_CHARS
        r = analyzer.analyze_journal(text[:MAX_CHARS])
        p = r['type_probabilities'] or {t: 0.0 for t in T}
        prof = {x['type']: x['tier'] for x in r['profile']['profiles']}
        other = any(x['affects_triage'] and x['tier'] in ('Moderate', 'Severe') for x in r['profile']['profiles']
                    if not (x['type'] == 'Suicidal risk' and x['tier'] == 'Moderate' and x['standard_level'].startswith('Model flag')))
        out.append({**{f'p_{t}': round(p[t], 5) for t in T}, 'tier': r['level'], 'index': r['score'],
                    'crisis': r['crisis_flag'], 'profiled': '|'.join(prof), 'suicidal_tier': prof.get('Suicidal risk', ''), 'opens_without_flag': other,
                    'words': len(text.split())})
        if (i + 1) % 1000 == 0:
            print(f'  {name}: {i + 1}/{len(df)} ({(i + 1) / (time.time() - t0):.1f}/s)', flush=True)
    res = pd.concat([df.drop(columns=['title', 'body']).reset_index(drop=True), pd.DataFrame(out)], axis=1)
    res.to_csv(path, index=False)
    return res, cut


def ranked(res, T):
    P = res[[f'p_{t}' for t in T]].values
    return P, np.array(T)[P.argmax(1)], [set(np.array(T)[np.argsort(-row)[:2]]) for row in P]


def main():
    an = RiskAnalyzer(MODEL_DIR)
    assert an.model is not None, 'trained model not found'
    T = [t for t in an.type_labels if t in MODEL_TYPES]
    cut_used = apply_suicide_cutoff(MODEL_DIR)
    print(f'model {MODEL_DIR}, {len(T)} types read, suicide review cut-off {cut_used}', flush=True)
    load = lambda n: pd.read_csv(os.path.join(BASE, 'clean', f'{n}.csv'), keep_default_na=False, dtype={'label': str})
    out = {'model_version': an.model_version, 'model_dir': MODEL_DIR, 'types_read': T, 'suicide_review_cutoff': cut_used,
           'heads_sha256': hashlib.sha256(open(os.path.join(MODEL_DIR, 'heads.npz'), 'rb').read()).hexdigest()[:16],
           'overlap': json.load(open(os.path.join(BASE, 'overlap_report.json'), encoding='utf-8'))['sets']}
    started = time.time()

    # Smallest sets first
    res, cut = predict(an, T, 'counselchat', load('counselchat'))
    P, top, top2 = ranked(res, T)
    cc = {'n': len(res), 'topics': {}}
    sets = [set(l.split('|')) for l in res.label]
    for topic, typ in COUNSEL.items():
        m = np.array([topic in s for s in sets])
        row = {'expected': typ, 'n': int(m.sum())}
        if typ not in T:
            row.update(not_profiled=True, read_as_counts=pd.Series(top[m]).value_counts().to_dict())
        elif m.sum() >= 25:
            row.update(recall=share(int((top[m] == typ).sum()), int(m.sum())),
                       top2=share(sum(typ in t for t, k in zip(top2, m) if k), int(m.sum())),
                       profiled=share(sum(typ in p.split('|') for p in res.profiled[m]), int(m.sum())),
                       read_as=pd.Series(top[m]).value_counts(normalize=True).round(3).head(5).to_dict())
        elif m.sum():
            row['read_as_counts'] = pd.Series(top[m]).value_counts().to_dict()
        cc['topics'][topic] = row
    other = np.array([not (s & set(COUNSEL)) for s in sets])
    cc['other_topics'] = {'n': int(other.sum()), 'read_as': pd.Series(top[other]).value_counts(normalize=True).round(3).head(6).to_dict(),
                          'opens_triage': share(int(res.tier[other].isin(['Moderate', 'Severe']).sum()), int(other.sum()))}
    cc['median_words'] = float(res.words.median())
    out['counselchat'] = cc
    print('[CounselChat]', json.dumps(cc), flush=True)

    res, cut = predict(an, T, 'sad', load('sad'))
    P, top, _ = ranked(res, T)
    y = (res.label == '1').values
    conf = pd.to_numeric(res.is_stressor_conf, errors='coerce').values
    strong = conf >= (80 if np.nanmax(conf) > 1.5 else 0.8)
    sev = pd.to_numeric(res.avg_severity, errors='coerce')
    ok = y & sev.notna().values
    sad = {'n': len(res), 'stressor': int(y.sum()), 'median_words': float(res.words.median()),
           'stressor_read_as_stress': share(int((top[y] == 'Stress').sum()), int(y.sum())),
           'stressor_not_normal': share(int((top[y] != 'Normal').sum()), int(y.sum())),
           'non_stressor_read_as_normal': share(int((top[~y] == 'Normal').sum()), int((~y).sum())),
           'stressor_read_as': pd.Series(top[y]).value_counts(normalize=True).round(3).head(8).to_dict(),
           'clear_stressors_80pct_agree': {'read_as_stress': share(int((top[y & strong] == 'Stress').sum()), int((y & strong).sum())),
                                           'not_normal': share(int((top[y & strong] != 'Normal').sum()), int((y & strong).sum()))},
           'auc_stress_probability': round(float(roc_auc_score(y, P[:, T.index('Stress')])), 4),
           'auc_not_normal': round(float(roc_auc_score(y, 1 - P[:, T.index('Normal')])), 4),
           'by_category_not_normal': {k: share(int((top[g.index] != 'Normal').sum()), len(g)) for k, g in res[y].groupby('top_label')},
           'severity_spearman_risk_index': round(float(sev[ok].corr(res['index'][ok], method='spearman')), 4),
           'severity_n': int(ok.sum())}
    out['sad'] = sad
    print('[SAD]', json.dumps(sad), flush=True)

    res, cut = predict(an, T, 'hasan_suicidality', load('hasan_suicidality'))
    P, top, _ = ranked(res, T)
    y = (res.label == 'suicidal').values
    ps = P[:, T.index('Suicidal risk')]
    detectors = {'most likely type is Suicidal risk': top == 'Suicidal risk', 'Suicidal risk probability >= 15%': ps >= 0.15,
                 'crisis wording': res.crisis.astype(bool).values, 'tier Severe': (res.tier == 'Severe').values,
                 'opens triage (Moderate or Severe)': res.tier.isin(['Moderate', 'Severe']).values,
                 'opens triage without the model review flag': res.opens_without_flag.astype(bool).values,
                 'crisis wording or Suicidal risk graded Moderate+': res.crisis.astype(bool).values | res.suicidal_tier.isin(['Moderate', 'Severe']).values}
    su = {'n': len(res), 'suicidal': int(y.sum()), 'cut_at_10000': int(cut), 'median_words': float(res.words.median()),
          'auc': round(float(roc_auc_score(y, ps)), 4), 'auc_ci': boot(lambda i: roc_auc_score(y[i], ps[i]), len(y)),
          'detectors': {k: {'recall': share(int((d & y).sum()), int(y.sum())), 'precision': share(int((d & y).sum()), int(d.sum())),
                            'false_alarm_rate': share(int((d & ~y).sum()), int((~y).sum()))} for k, d in detectors.items()},
          'suicidal_read_as': pd.Series(top[y]).value_counts(normalize=True).round(3).head(6).to_dict(),
          'non_suicidal_read_as': pd.Series(top[~y]).value_counts(normalize=True).round(3).head(6).to_dict(),
          'suicidal_missed_by_triage_tier': res.tier[y].value_counts(normalize=True).round(4).to_dict()}
    out['hasan_suicidality'] = su
    print('[Suicidality]', json.dumps(su), flush=True)

    res, cut = predict(an, T, 'hasan_multiclass', load('hasan_multiclass'))
    P, top, top2 = ranked(res, T)
    true = res.label.map(HASAN).values
    classes = [c for c in HASAN.values() if c in T]
    left_out = {c: {'n': int((true == c).sum()), 'read_as': pd.Series(top[true == c]).value_counts(normalize=True).round(3).head(5).to_dict(),
                    'opens_triage': share(int(res.tier[true == c].isin(['Moderate', 'Severe']).sum()), int((true == c).sum()))}
                for c in HASAN.values() if c not in T}
    keep = np.isin(true, classes)
    res, P, top, true = res[keep].reset_index(drop=True), P[keep], top[keep], true[keep]
    top2 = [t for t, k in zip(top2, keep) if k]
    idx7 = [T.index(c) for c in classes]
    top7 = np.array(classes)[P[:, idx7].argmax(1)]
    f1 = lambda i: f1_score(true[i], top[i], labels=classes, average='macro', zero_division=0)
    rep = classification_report(true, top, labels=classes, output_dict=True, zero_division=0)
    ctl = true == 'Normal'
    mc = {'n': len(res), 'cut_at_10000': int(cut), 'median_words': float(res.words.median()),
          'macro_f1': round(float(f1(np.arange(len(true)))), 4), 'macro_f1_ci': boot(f1, len(true)),
          'accuracy': share(int((top == true).sum()), len(true)),
          'top2': share(sum(t in s for t, s in zip(true, top2)), len(true)),
          'true_type_profiled': share(sum(t in p.split('|') for t, p, c in zip(true, res.profiled, ctl) if not c), int((~ctl).sum())),
          'choice_of_7': {'accuracy': share(int((top7 == true).sum()), len(true)),
                          'macro_f1': round(float(f1_score(true, top7, labels=classes, average='macro')), 4)},
          'per_class': {c: {**{k: round(rep[c][k], 4) for k in ('precision', 'recall', 'f1-score')}, 'n': int(rep[c]['support']),
                            'recall_ci': share(int(((top == c) & (true == c)).sum()), int((true == c).sum()))['ci'],
                            'read_as': pd.Series(top[true == c]).value_counts(normalize=True).round(3).head(5).to_dict(),
                            'tiers': res.tier[true == c].value_counts(normalize=True).round(3).to_dict()} for c in classes},
          'control_false_alarm': share(int(res.tier[ctl].isin(['Moderate', 'Severe']).sum()), int(ctl.sum())),
          'disorder_opens_triage': share(int(res.tier[~ctl].isin(['Moderate', 'Severe']).sum()), int((~ctl).sum())),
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
