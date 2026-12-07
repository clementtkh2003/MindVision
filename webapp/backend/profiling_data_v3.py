"""
Builds the training data for MindVision run 7: one model per mental health issue (8 models).

ISSUES (Malaysia's leading issues that can be learned from journal text; see Documentation/Plan_per_issue_models.md):
  Depression, Anxiety, Stress, Suicidal risk, Substance use, Psychosis (schizophrenia), Bipolar, PTSD

Every post gets a label for each issue: 1 (has it), 0 (does not) or -1 (unknown: not used for that issue).
  - A post from a source about issue X is 1 for X and 0 for the others, except where a post of that kind often
    also shows another issue; that issue is then unknown, not 0 (UNKNOWN below).
  - Normal posts and posts about the four types without a model (personality disorder, eating disorder, ADHD,
    autism) are 0 for every issue, except as listed in UNKNOWN.
  - Dreaddit passages (Turcan & McKeown, 2019; they are also DepSeverity's posts and Sarkar's Stress posts and part
    of its Normal posts) carry two expert labels: stress from Dreaddit's annotators and depression from
    DepSeverity's. So a passage can be 1 for both. Their other issues are unknown (the passages come from forums
    such as r/ptsd and r/anxiety, but nobody rated those issues).
  - DepSign posts (depression level only): depression 1 for moderate / severe, 0 for "not depression"; others unknown.

Depression severity (Minimal / Mild / Moderate / Severe) is kept for DepSeverity and DepSign posts, exactly as in
run 6, for the depression model's second output. No other issue has expert severity labels.

Splits: every post in run 6's files (dataset/processed_profiler_v2_sev) keeps its split, so run 6 and the new models
can be compared on the same validation posts. Posts new to run 7 are split 80/10/10 by source group (seed 42).
A text is used once (same key as run 6: letters and digits of the cleaned text, first 300).

Per-issue training files: positives (at most POS_CAP, run 6's training positives first) and twice as many
negatives, half spread evenly over all groups and half over the groups most easily confused with that issue.
The depression files also hold every post with an expert depression level.

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/profiling_data_v3.py
Writes dataset/processed_issue_models_v3/: posts_{train,val,test}.csv (all posts, all labels),
       <issue>/{train,val}.csv (what each model trains and picks its epoch on), summary.json
"""
import json
import os
import re
import sys

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from text_cleaning import clean_text  # noqa: E402

ISSUES = ['Depression', 'Anxiety', 'Stress', 'Suicidal risk', 'Substance use', 'Psychosis', 'Bipolar', 'PTSD']
SLUG = {i: re.sub(r'[^a-z]+', '_', i.lower()).strip('_') for i in ISSUES}
OTHER_TYPES = ['Normal', 'Personality disorder', 'Eating disorder', 'ADHD', 'Autism']
RUN6_TYPES = ['Normal', 'Depression', 'Anxiety', 'Stress', 'Suicidal risk', 'Bipolar', 'Personality disorder',
              'PTSD', 'Eating disorder', 'Substance use', 'ADHD', 'Autism', 'Psychosis']
SEVERITY_LABELS = ['Minimal', 'Mild', 'Moderate', 'Severe']

# For posts of the key's kind, these issues are unknown instead of 0 (the two often occur together)
UNKNOWN = {
    'Suicidal risk': ['Depression'],            # thoughts of death / suicide are a depression criterion (DSM-5-TR MDD A9, PHQ-9 item 9)
    'Bipolar': ['Depression'],                  # bipolar disorder includes major depressive episodes (DSM-5-TR)
    'PTSD': ['Anxiety'],                        # PTSD's arousal and reactivity symptoms; an anxiety disorder before DSM-5
    'Anxiety': ['Stress'],                      # 64% of Dreaddit's r/anxiety passages were rated stressed by its annotators
    'Personality disorder': ['Suicidal risk'],  # borderline personality disorder criterion 5: recurrent suicidal behaviour
}
# Groups most easily confused with each issue (half of its negatives come from these)
CONFUSABLE = {
    'Depression': ['Stress', 'Anxiety', 'DepSign', 'Dreaddit', 'Normal'],
    'Anxiety': ['Depression', 'PTSD', 'Dreaddit', 'Normal'],
    'Stress': ['Dreaddit', 'Normal', 'Depression'],
    'Suicidal risk': ['Depression', 'Bipolar', 'Stress'],
    'Substance use': ['Depression', 'Bipolar', 'Psychosis', 'Normal'],
    'Psychosis': ['Bipolar', 'Anxiety', 'Depression', 'PTSD'],
    'Bipolar': ['Depression', 'Psychosis', 'Personality disorder', 'Anxiety'],
    'PTSD': ['Anxiety', 'Depression', 'Personality disorder', 'Stress'],
}
POS_CAP = 8000           # training positives per issue (keeps each model near 2-3 hours on this CPU)
VAL_POS_CAP = 1500       # validation positives per issue for picking the epoch
NEG_PER_POS = 2
SEED = 42

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, 'dataset')
RUN6 = os.path.join(DATA, 'processed_profiler_v2_sev')
LOW = os.path.join(DATA, 'Reddit_MentalHealth_Low2020')
LOW_MORE = os.path.join(DATA, 'Reddit_MentalHealth_Low2020_more')
DREADDIT = os.path.join(DATA, 'Dreaddit_Turcan2019')
OUT = os.path.join(DATA, 'processed_issue_models_v3')


def key(cleaned):
    return re.sub(r'[^a-z0-9]', '', cleaned.lower())[:300]


def _low(folder, name, period):
    return pd.read_csv(os.path.join(folder, f'{name}_{period}_features_tfidf_256.csv'), usecols=['post'])['post'].tolist()


def _new_sources():
    """(texts, group, source) for every source; posts already in run 6's files are skipped later."""
    sarkar = pd.read_csv(os.path.join(DATA, 'Sentiment Analysis for Mental Health by Suchintika Sarkar.csv'))
    sarkar = sarkar.dropna(subset=['statement', 'status'])
    status = {'Suicidal': 'Suicidal risk'}
    for s, g in sarkar.groupby('status'):
        yield g['statement'].tolist(), status.get(s, s), 'Sarkar'
    patricia = pd.read_csv(os.path.join(DATA, 'Mental Health Data (Anxiety) by Michelle Belice Patricia.csv'))
    yield patricia['post'].dropna().tolist(), 'Anxiety', 'Patricia:healthanxiety'
    for name, period, group in (('fitness', '2018', 'Normal'), ('parenting', '2018', 'Normal'),
                                ('meditation', '2018', 'Normal'), ('teaching', 'pre', 'Normal'),
                                ('bipolarreddit', 'pre', 'Bipolar'), ('bpd', '2018', 'Personality disorder'),
                                ('ptsd', 'pre', 'PTSD'), ('EDAnonymous', 'pre', 'Eating disorder'),
                                ('addiction', 'pre', 'Substance use'), ('alcoholism', 'pre', 'Substance use'),
                                ('adhd', '2018', 'ADHD'), ('autism', 'pre', 'Autism'),
                                ('schizophrenia', 'pre', 'Psychosis')):
        yield _low(LOW, name, period), group, f'Low:{name}'
    for name, period, group in (('depression', 'pre', 'Depression'), ('suicidewatch', 'pre', 'Suicidal risk'),
                                ('anxiety', 'pre', 'Anxiety'), ('healthanxiety', 'pre', 'Anxiety'),
                                ('socialanxiety', 'pre', 'Anxiety'), ('addiction', '2018', 'Substance use'),
                                ('alcoholism', '2018', 'Substance use'), ('schizophrenia', '2018', 'Psychosis'),
                                ('bipolarreddit', '2018', 'Bipolar'), ('ptsd', '2018', 'PTSD')):
        yield _low(LOW_MORE, name, period), group, f'Low:{name}_{period}'


def _expert_labels():
    """Dreaddit stress label and DepSeverity depression rating, by key."""
    dr = pd.concat([pd.read_csv(os.path.join(DREADDIT, f)) for f in ('dreaddit-train.csv', 'dreaddit-test.csv')])
    stress = {}
    texts = {}
    for t, lab in zip(dr.text.astype(str), dr.label):
        c = clean_text(t)
        stress[key(c)] = int(lab)
        texts[key(c)] = c
    ds = pd.read_csv(os.path.join(DATA, 'DepSeverity_Naseem2022', 'Reddit_depression_dataset.csv')).dropna()
    rating = {}
    for t, lab in zip(ds.text.astype(str), ds.label):
        c = clean_text(t)
        rating[key(c)] = SEVERITY_LABELS.index({'minimum': 'Minimal'}.get(lab.strip().lower(), lab.strip().capitalize()))
        texts.setdefault(key(c), c)
    return stress, rating, texts


def _labels(group, k, stress, rating, dep_sev):
    lab = {i: -1 for i in ISSUES}
    if group in ISSUES or group in OTHER_TYPES:
        for i in ISSUES:
            lab[i] = 1 if i == group else 0
        for i in UNKNOWN.get(group, []):
            lab[i] = -1
    if k in stress:                             # Dreaddit passage: only its two expert labels are known
        lab = {i: -1 for i in ISSUES}
        lab['Stress'] = stress[k]
    level = rating.get(k, dep_sev)
    if group in ('Dreaddit', 'DepSign') or k in stress or k in rating:
        lab['Depression'] = -1 if level is None or level < 0 else (-1 if level == 1 else int(level >= 2))
    return lab


def build_posts():
    stress, rating, expert_texts = _expert_labels()
    rows = {}

    # 1. Run 6's posts keep their split; type rows and severity rows of the same text are merged
    for split in ('train', 'val', 'test'):
        df = pd.read_csv(os.path.join(RUN6, f'{split}.csv'))
        for text, typ, sev, source in zip(df.text.astype(str), df.type, df.severity, df.source):
            k = key(text)
            r = rows.setdefault(k, {'text': text, 'key': k, 'split': split, 'in_run6': True, 'group': None,
                                    'source': source, 'dep_severity': -1, 'run6_type': ''})
            assert r['split'] == split, f'run 6 has a text in two splits: {k[:40]}'
            if typ >= 0:
                r['run6_type'] = RUN6_TYPES[typ]
                r['group'] = RUN6_TYPES[typ]
            if sev >= 0:
                r['dep_severity'] = int(sev)
                if r['group'] is None:
                    r['group'] = 'DepSign' if source.startswith('DepSign') else 'DepSeverity'
    run6_keys = set(rows)

    # 2. New posts, one group each; a text that two sources label differently is left out
    new, conflicted = {}, set()
    for texts, group, source in _new_sources():
        for t in texts:
            c = clean_text(str(t))
            if len(c.split()) < 5:
                continue
            k = key(c)
            if k in run6_keys:
                continue
            if k in new and new[k]['group'] != group:
                conflicted.add(k)
            new.setdefault(k, {'text': c, 'key': k, 'split': None, 'in_run6': False, 'group': group,
                               'source': source, 'dep_severity': -1, 'run6_type': ''})
    for k in conflicted:
        new.pop(k)
    for k, c in expert_texts.items():          # Dreaddit / DepSeverity passages not in run 6 or in another source
        if k not in run6_keys and k not in new and len(c.split()) >= 5:
            new[k] = {'text': c, 'key': k, 'split': None, 'in_run6': False, 'group': 'Dreaddit',
                      'source': 'Dreaddit' if k in stress else 'DepSeverity', 'dep_severity': -1, 'run6_type': ''}

    # Dreaddit passages form their own group wherever they came from (Sarkar Stress / Normal, DepSeverity)
    for r in list(rows.values()) + list(new.values()):
        if r['key'] in stress or r['group'] == 'DepSeverity':
            r['group'] = 'Dreaddit'
        if r['dep_severity'] < 0 and r['key'] in rating:
            r['dep_severity'] = rating[r['key']]

    new_df = pd.DataFrame(new.values())
    train_part, rest = train_test_split(new_df, test_size=0.2, stratify=new_df.group, random_state=SEED)
    val_part, test_part = train_test_split(rest, test_size=0.5, stratify=rest.group, random_state=SEED)
    for part, name in ((train_part, 'train'), (val_part, 'val'), (test_part, 'test')):
        for k in part.key:
            new[k]['split'] = name

    posts = pd.DataFrame(list(rows.values()) + list(new.values()))
    labs = [_labels(g, k, stress, rating, s) for g, k, s in zip(posts.group, posts.key, posts.dep_severity)]
    for i in ISSUES:
        posts[SLUG[i]] = [lab[i] for lab in labs]
    return posts, len(conflicted)


def _issue_files(posts, issue):
    """Positives, negatives (half spread evenly over groups, half over confusable groups) and expert severity rows."""
    col = SLUG[issue]
    rng = np.random.RandomState(SEED)
    out = {}
    for split, cap in (('train', POS_CAP), ('val', VAL_POS_CAP)):
        p = posts[posts.split == split]
        # Depression: posts with an expert level are all added below, on top of the capped positives
        expert = p[p.dep_severity >= 0] if issue == 'Depression' else p.iloc[0:0]
        p = p[~p.key.isin(set(expert.key))]
        pos = p[p[col] == 1]
        if len(pos) > cap:
            first = pos[pos.in_run6]
            rest = pos[~pos.in_run6].sample(frac=1, random_state=SEED)
            pos = pd.concat([first, rest]).head(cap) if len(first) < cap else first.sample(cap, random_state=SEED)
        neg_pool = p[p[col] == 0]
        n_neg = NEG_PER_POS * len(pos)
        chosen = set()

        def take(groups, n):
            groups = [g for g in groups if (neg_pool.group == g).any()]
            if not groups:
                return
            share = int(np.ceil(n / len(groups)))
            for g in groups:
                cand = neg_pool[(neg_pool.group == g) & ~neg_pool.key.isin(chosen)]
                chosen.update(cand.sample(min(share, len(cand)), random_state=rng).key)

        take(sorted(neg_pool.group.unique()), n_neg // 2)
        take(CONFUSABLE[issue], n_neg - n_neg // 2)
        short = n_neg - len(chosen)
        if short > 0:                               # a small group ran out: fill from the rest
            cand = neg_pool[~neg_pool.key.isin(chosen)]
            chosen.update(cand.sample(min(short, len(cand)), random_state=rng).key)
        neg = neg_pool[neg_pool.key.isin(chosen)]
        df = pd.concat([pos, neg, expert]).sample(frac=1, random_state=SEED)
        out[split] = pd.DataFrame({
            'text': df.text, 'present': df[col].astype(int),
            'severity': df.dep_severity.astype(int) if issue == 'Depression' else -1,
            'group': df.group, 'source': df.source, 'in_run6': df.in_run6})
    return out


def build():
    posts, n_conflicted = build_posts()
    os.makedirs(OUT, exist_ok=True)
    summary = {'issues': ISSUES, 'slugs': SLUG, 'unknown_rule': UNKNOWN, 'confusable': CONFUSABLE,
               'pos_cap': POS_CAP, 'val_pos_cap': VAL_POS_CAP, 'neg_per_pos': NEG_PER_POS,
               'new_texts_left_out_two_labels': n_conflicted, 'posts': {}, 'issue_files': {}}
    cols = ['text', 'key', 'group', 'source', 'in_run6', 'run6_type', 'dep_severity'] + [SLUG[i] for i in ISSUES]
    for split in ('train', 'val', 'test'):
        p = posts[posts.split == split].sample(frac=1, random_state=SEED)[cols]
        p.to_csv(os.path.join(OUT, f'posts_{split}.csv'), index=False)
        summary['posts'][split] = {
            'rows': len(p), 'in_run6': int(p.in_run6.sum()),
            'groups': {k: int(v) for k, v in p.group.value_counts().items()},
            'labels': {i: {'1': int((p[SLUG[i]] == 1).sum()), '0': int((p[SLUG[i]] == 0).sum()),
                           'unknown': int((p[SLUG[i]] == -1).sum())} for i in ISSUES},
            'depression_levels': {SEVERITY_LABELS[k]: int(v) for k, v in
                                  p[p.dep_severity >= 0].dep_severity.value_counts().sort_index().items()},
        }
    for issue in ISSUES:
        files = _issue_files(posts, issue)
        os.makedirs(os.path.join(OUT, SLUG[issue]), exist_ok=True)
        summary['issue_files'][issue] = {}
        for split, df in files.items():
            df.to_csv(os.path.join(OUT, SLUG[issue], f'{split}.csv'), index=False)
            summary['issue_files'][issue][split] = {
                'rows': len(df), 'positives': int((df.present == 1).sum()), 'negatives': int((df.present == 0).sum()),
                'severity_only': int((df.present == -1).sum()),
                'positive_sources': {k: int(v) for k, v in df[df.present == 1].source.value_counts().items()},
                'negative_groups': {k: int(v) for k, v in df[df.present == 0].group.value_counts().items()},
            }
    with open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2)
    return summary


if __name__ == '__main__':
    s = build()
    for split, v in s['posts'].items():
        print(split, v['rows'], 'posts,', v['in_run6'], 'from run 6')
        print('  ', {i: v['labels'][i]['1'] for i in ISSUES})
    for issue, v in s['issue_files'].items():
        print(f"{issue:14s} train {v['train']['rows']:6d} (+{v['train']['positives']}/-{v['train']['negatives']})  "
              f"val {v['val']['rows']:5d} (+{v['val']['positives']}/-{v['val']['negatives']})")
