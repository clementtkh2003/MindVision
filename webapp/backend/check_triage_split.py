"""
Checks a model folder whose level rules read another model's type probabilities (ensemble.json
"triage_from_severity_member": run 12 shown, run 6 deciding) against that other model alone, through the app's path
(RiskAnalyzer.analyze_journal, text cut at 10,000 characters, no questionnaires, no demographics).

Must be equal on every post: the journal's level, whether it opens a triage case (Moderate/Severe), every type graded
Mild or higher with its level, and, from Mild up, the deciding type and the risk index. Reported only: posts whose
shown type reading differs, flags or severity raises whose bar disagrees with the triage model, risk index
differences on Minimal journals (the index uses the deciding type's triage probability, and at Minimal the listed
types follow the shown model), and time per text.

Run: webapp/venv/Scripts/python.exe -I webapp/backend/check_triage_split.py [--model=<split dir>] [--base=<dir>] [--n=500]
Posts: n validation posts (dataset/processed_profiler_v2_8issues/val.csv) and n Hasan & Saquer suicidality posts,
each a fixed sample (seed 42). Only an equality check: nothing is chosen from these posts.
Writes <model>/triage_split_check.json.
"""
import json
import os
import sys
import time

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
import clinical_standards as cs  # noqa: E402
from profiling_data import ROOT  # noqa: E402
from risk_analyzer import RiskAnalyzer  # noqa: E402
from script_options import HERE, option  # noqa: E402
from text_cleaning import clean_text  # noqa: E402

SPLIT = os.path.abspath(option('model', os.path.join(HERE, 'models', 'mindvision_profiler_v2_run12_shown_run6_rules')))
BASE_MODEL = os.path.abspath(option('base', os.path.join(HERE, 'models', 'mindvision_profiler_v2_run6_sev')))
N = int(option('n', '500'))
MAX_CHARS = 10000
SEED = 42


def joined(title, body):
    title, body = str(title or '').strip(), str(body or '').strip()
    if not title:
        return body
    return (title + ('' if title[-1] in '.?!' else '.') + ' ' + body).strip()


def graded(r):
    return sorted((p['type'], p['tier']) for p in r['profile']['profiles'] if cs.RANK[p['tier']] >= cs.RANK['Mild'])


def main():
    split, base = RiskAnalyzer(SPLIT), RiskAnalyzer(BASE_MODEL)
    assert split.members and split.triage_from_severity_member, f'{SPLIT} does not read a triage model'
    assert os.path.normcase(split.severity_member.model_dir) == os.path.normcase(BASE_MODEL), \
        'the base must be the folder the split reads its levels from'
    cut_file = os.path.join(SPLIT, 'suicide_review_cutoff.json')
    if os.path.exists(cut_file):
        assert json.load(open(cut_file, encoding='utf-8'))['chosen']['cutoff'] == cs.SUICIDE_REVIEW_PROBABILITY, \
            'the split folder should use the triage model\'s (deployed) suicide review cut-off'
    val = pd.read_csv(os.path.join(ROOT, 'dataset', 'processed_profiler_v2_8issues', 'val.csv'))
    hasan = pd.read_csv(os.path.join(ROOT, 'Testing Dataset', 'External validation', 'clean', 'hasan_suicidality.csv'),
                        keep_default_na=False, dtype={'label': str})
    sets = {'validation': val.sample(min(N, len(val)), random_state=SEED).text.astype(str).tolist(),
            'hasan_suicidality': [joined(t, b) for t, b in
                                  hasan.sample(min(N, len(hasan)), random_state=SEED)[['title', 'body']].values]}
    out = {'split': SPLIT, 'base': BASE_MODEL, 'split_version': split.model_version, 'base_version': base.model_version,
           'suicide_review_cutoff': cs.SUICIDE_REVIEW_PROBABILITY, 'sets': {}}
    secs = {'split': 0.0, 'base': 0.0}
    for name, texts in sets.items():
        c = dict.fromkeys(['posts', 'level_differs', 'case_differs', 'graded_types_differ', 'deciding_type_differs_mild_up',
                           'index_differs_mild_up', 'index_differs_minimal', 'cases', 'shown_top_type_differs',
                           'shown_types_not_from_member', 'flag_with_bar_under_20pct', 'flags',
                           'depression_raise_with_bar_under_15pct', 'depression_raises'], 0)
        examples = []
        for i, text in enumerate(texts):
            text = text[:MAX_CHARS]
            t0 = time.time(); a = split.analyze_journal(text); secs['split'] += time.time() - t0
            t0 = time.time(); b = base.analyze_journal(text); secs['base'] += time.time() - t0
            c['posts'] += 1
            mild_up = cs.RANK[b['level']] >= cs.RANK['Mild']
            diffs = {'level_differs': a['level'] != b['level'],
                     'case_differs': (cs.RANK[a['level']] >= 2) != (cs.RANK[b['level']] >= 2),
                     'graded_types_differ': graded(a) != graded(b),
                     'deciding_type_differs_mild_up': mild_up and a['deciding_type'] != b['deciding_type'],
                     'index_differs_mild_up': mild_up and a['score'] != b['score']}
            for k, v in diffs.items():
                c[k] += bool(v)
            if any(diffs.values()) and len(examples) < 5:
                examples.append({'text': text[:200], 'split': [a['level'], graded(a), a['deciding_type'], a['score']],
                                 'base': [b['level'], graded(b), b['deciding_type'], b['score']]})
            c['index_differs_minimal'] += (not mild_up) and a['score'] != b['score']
            c['cases'] += cs.RANK[b['level']] >= 2
            top = lambda r: max((t for t in r['type_probabilities'] if t != 'Normal'), key=r['type_probabilities'].get)
            c['shown_top_type_differs'] += top(a) != top(b)
            if i < 50:   # the shown reading is the member's own output
                own = split.members[0]._predict(clean_text(text))[0]
                c['shown_types_not_from_member'] += any(abs(a['type_probabilities'][t] - own[t]) > 1e-6
                                                        for t in a['type_probabilities'])
            for p in a['profile']['profiles']:
                if p['type'] == 'Suicidal risk' and p['standard_level'] == 'Model flag for counselor review':
                    c['flags'] += 1
                    c['flag_with_bar_under_20pct'] += (p['probability'] or 0) < cs.SUICIDE_REVIEW_PROBABILITY
                if p['type'] == 'Depression' and p['standard_level'].endswith('(text severity model)'):
                    c['depression_raises'] += 1
                    c['depression_raise_with_bar_under_15pct'] += (p['probability'] or 0) < 0.15
            if (i + 1) % 100 == 0:
                print(f'  {name}: {i + 1}/{len(texts)}', flush=True)
        c['examples_of_differences'] = examples
        out['sets'][name] = c
        print(f'[{name}] ' + json.dumps({k: v for k, v in c.items() if k != 'examples_of_differences'}), flush=True)
    total = sum(s['posts'] for s in out['sets'].values())
    must = ['level_differs', 'case_differs', 'graded_types_differ', 'deciding_type_differs_mild_up', 'index_differs_mild_up',
            'shown_types_not_from_member']
    out['seconds_per_text'] = {k: round(v / total, 4) for k, v in secs.items()}
    out['note'] = 'seconds per text: the two folders alternate post by post, so they share the laptop\'s state'
    out['equal_where_required'] = all(s[k] == 0 for s in out['sets'].values() for k in must)
    path = os.path.join(SPLIT, 'triage_split_check.json')
    json.dump(out, open(path, 'w', encoding='utf-8'), indent=1)
    print('equal where required:', out['equal_where_required'], '| seconds per text', out['seconds_per_text'])
    print('saved', path)


if __name__ == '__main__':
    main()
