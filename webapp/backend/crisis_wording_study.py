"""Warning wording for every type of issue (19 Dec 2026, the user's request): which phrases mark a journal of each
type as needing a counselor, and what opening a case on them would cost.

  mine     training split only: phrases (2-4 words) that set each type's posts apart from the other types', by the
           weighted log-odds ratio with an informative Dirichlet prior (Monroe, Colaresi & Quinn, 2008). The candidate
           wording is picked by hand from this list and the standards' signs (clinical_standards._SIGNS), never from
           the validation split or the external sets.
  measure  the picked wording (warning_wording.py, since 19 Dec 2026 used by the app): per type, the share of posts it would open a case for,
           on its own and added to the current rule (crisis wording or Suicidal risk >= 0.15), on the validation split
           (run 13's cached probabilities) and the two Hasan & Saquer (2025) sets (run 13's saved predictions).

Output: models/crisis_wording_study/ (mined_phrases.json, measurement.json).
Run: webapp/venv/Scripts/python.exe -I webapp/backend/crisis_wording_study.py mine|measure
"""
import json
import os
import re
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DATA = os.path.join(ROOT, 'dataset', 'processed_types_v3')
EXT = os.path.join(ROOT, 'Testing Dataset', 'External validation', 'clean')
OUT = os.path.join(HERE, 'models', 'crisis_wording_study')
RUN13 = os.path.join(HERE, 'models', 'mindvision_profiler_v3_run13_types256')
TYPES = json.load(open(os.path.join(DATA, 'summary.json'), encoding='utf-8'))['type_labels']
CUTOFF = 0.15


def mine():
    from sklearn.feature_extraction.text import CountVectorizer
    tr = pd.read_csv(os.path.join(DATA, 'train.csv'), keep_default_na=False)
    vec = CountVectorizer(ngram_range=(2, 4), min_df=15, binary=True, lowercase=True, token_pattern=r"(?u)\b\w+\b")
    X = vec.fit_transform(tr.text).tocsc()
    terms = np.array(vec.get_feature_names_out())
    y = tr.type.values
    n_all = X.sum(axis=0).A1.astype(float)                        # documents containing each phrase
    prior = n_all / n_all.sum() * 500.0                            # informative Dirichlet prior
    out = {}
    for k, t in enumerate(TYPES):
        a = X[y == k].sum(axis=0).A1.astype(float)
        b = n_all - a
        na, nb, a0 = a.sum(), b.sum(), prior.sum()
        d = np.log((a + prior) / (na + a0 - a - prior)) - np.log((b + prior) / (nb + a0 - b - prior))
        z = d / np.sqrt(1.0 / (a + prior) + 1.0 / (b + prior))
        order = np.argsort(-z)[:150]
        normal = X[y == 0].sum(axis=0).A1
        out[t] = [{'phrase': terms[i], 'z': round(float(z[i]), 1), 'posts_of_type': int(a[i]),
                   'share_of_type': round(float(a[i] / (y == k).sum()), 4), 'precision': round(float(a[i] / n_all[i]), 3),
                   'normal_posts': int(normal[i])} for i in order]
    os.makedirs(OUT, exist_ok=True)
    json.dump({'source': 'processed_types_v3/train.csv', 'method': 'weighted log-odds, informative Dirichlet prior (500)',
               'min_df': 15, 'phrases': out}, open(os.path.join(OUT, 'mined_phrases.json'), 'w', encoding='utf-8'), indent=1)
    for t in TYPES:
        print(f'\n== {t} ==')
        print('  '.join(f"{r['phrase']}({r['posts_of_type']},{r['precision']:.2f})" for r in out[t][:150]))


def hits(texts, compiled):
    """{name: bool array} for each wording group, on raw or cleaned text (quotes straightened)."""
    texts = [str(s).replace('\u2019', "'").replace('\u2018', "'") for s in texts]
    return {name: np.array([bool(rx.search(s)) for s in texts]) for name, rx in compiled.items()}


def measure():
    sys.path.insert(0, HERE)
    import risk_analyzer
    from warning_wording import WORDING
    compiled = {f'{t}: {g}': re.compile('|'.join(p), re.I) for t, groups in WORDING.items() for g, (lvl, p) in groups.items()}
    level_of = {f'{t}: {g}': lvl for t, groups in WORDING.items() for g, (lvl, p) in groups.items()}
    current = risk_analyzer._CRISIS_RE
    sets = {}

    va = pd.read_csv(os.path.join(DATA, 'val.csv'), keep_default_na=False)
    P = np.load(os.path.join(RUN13, 'validation_probabilities.npz'))['types']
    sets['validation'] = (va.text.values, np.array([TYPES[i] for i in va.type]), {t: P[:, i] for i, t in enumerate(TYPES)})
    name_map = {'control': 'Normal', 'depression': 'Depression', 'anxiety': 'Anxiety', 'bipolar': 'Bipolar',
                'cptsd': 'PTSD', 'schizophrenia': 'Psychosis', 'adhd': 'ADHD (not a type)'}
    for n, lab in (('hasan_multiclass', name_map), ('hasan_suicidality', {'suicidal': 'Suicidal', 'non-suicidal': 'Non-suicidal'})):
        d = pd.read_csv(os.path.join(EXT, f'{n}.csv'), keep_default_na=False, dtype={'label': str})
        p = pd.read_csv(os.path.join(EXT, f'predictions_{n}_run13.csv'), keep_default_na=False, dtype={'label': str})
        assert (d.label.values == p.label.values).all()
        text = (d.title.str.strip() + '. ' + d.body.str.strip()).str[:5000].values
        sets[n] = (text, d.label.map(lab).values, {t: pd.to_numeric(p[f'p_{t}']).values for t in TYPES})

    res = {'cutoff': CUTOFF, 'groups': {k: {'level': level_of[k], 'patterns': WORDING[k.split(': ')[0]][k.split(': ')[1]][1]}
                                        for k in compiled}, 'sets': {}}
    for sname, (text, lab, probs) in sets.items():
        ps = probs['Suicidal risk']
        h = hits(text, compiled)
        cur = np.array([bool(current.search(str(s).replace('\u2019', "'"))) for s in text]) | (ps >= CUTOFF)
        new_any = np.zeros(len(text), bool)
        for v in h.values():
            new_any |= v
        # gated: a type's Moderate wording counts only when the model gives that type at least the cut-off
        gated = np.zeros(len(text), bool)
        for k, v in h.items():
            t = k.split(': ')[0]
            gated |= v & ((probs[t] >= CUTOFF) if (level_of[k] == 'Moderate' and t in probs) else True)
        severe_new = np.zeros(len(text), bool)
        for k, v in h.items():
            if level_of[k] == 'Severe':
                severe_new |= v
        per_class = {}
        for c in pd.unique(lab):
            m = lab == c
            per_class[c] = {'n': int(m.sum()),
                            'current_rule': round(float(cur[m].mean()), 4),
                            'new_wording_alone': round(float(new_any[m].mean()), 4),
                            'current_plus_new': round(float((cur | new_any)[m].mean()), 4),
                            'added_by_new': round(float((new_any & ~cur)[m].mean()), 4),
                            'current_plus_gated': round(float((cur | gated)[m].mean()), 4),
                            'new_severe_wording': round(float(severe_new[m].mean()), 4),
                            'groups': {k: round(float(v[m].mean()), 4) for k, v in h.items() if v[m].any()}}
        res['sets'][sname] = per_class
        print(f'\n== {sname} ==  (current rule | new wording alone | current + new | added | Severe wording | current + gated)')
        for c, r in sorted(per_class.items()):
            print(f"  {c:20s} n={r['n']:5d}  {r['current_rule']:6.1%}  {r['new_wording_alone']:6.1%}  "
                  f"{r['current_plus_new']:6.1%}  +{r['added_by_new']:5.1%}  {r['new_severe_wording']:5.1%}  {r['current_plus_gated']:6.1%}")
    json.dump(res, open(os.path.join(OUT, 'measurement.json'), 'w', encoding='utf-8'), indent=1)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    {'mine': mine, 'measure': measure}[sys.argv[1]]()
