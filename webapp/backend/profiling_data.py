"""
Builds the training data for the MindVision profiling model (v2).

The model has two outputs, so there are two kinds of rows:
  - type rows:     which mental health type the text is about (13 classes, from forum labels)
  - severity rows: how severe the depression described in the text is (4 levels, expert-annotated)
A row has a label for one output only; the other is -1 and is ignored by the loss.

Sources (all in the project's dataset/ folder):
  Sarkar (2024) Sentiment Analysis for Mental Health   Normal, Depression, Anxiety, Stress, Suicidal,
                                                       Bipolar, Personality disorder
  Low et al. (2020) Reddit Mental Health Dataset       PTSD, eating disorder, substance use, ADHD, autism,
                                                       psychosis, extra bipolar / personality posts, and
                                                       long non-clinical posts used as Normal
  Patricia (2024) r/healthanxiety posts               Anxiety
  Naseem et al. (2022) DepSeverity                     Minimal / Mild / Moderate / Severe depression; its posts are
                                                       also in Sarkar's data (mostly as Stress), and its ratings
                                                       decide their type where the two disagree (see _type_rows)
  Kayalvizhi & Thenmozhi (2022) DepSign (LT-EDI)       not depressed / moderate / severe (official splits)

Run:  webapp/venv/Scripts/python.exe webapp/backend/profiling_data.py
Writes dataset/processed_profiler_v2/{train,val,test}.csv and summary.json
"""
import json
import os
import re
import sys

import pandas as pd
from sklearn.model_selection import train_test_split

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from text_cleaning import clean_text  # noqa: E402  (shared with risk_analyzer.py)

TYPE_LABELS = [
    'Normal', 'Depression', 'Anxiety', 'Stress', 'Suicidal risk', 'Bipolar', 'Personality disorder',
    'PTSD', 'Eating disorder', 'Substance use', 'ADHD', 'Autism', 'Psychosis',
]
SEVERITY_LABELS = ['Minimal', 'Mild', 'Moderate', 'Severe']

PER_TYPE_CAP = 3000          # keeps classes balanced and training time near 3 hours on CPU
SEED = 42

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, 'dataset')
LOW = os.path.join(DATA, 'Reddit_MentalHealth_Low2020')
OUT = os.path.join(DATA, 'processed_profiler_v2')

def _key(text):
    return re.sub(r'[^a-z0-9]', '', text.lower())[:300]


def _low(name, period):
    path = os.path.join(LOW, f'{name}_{period}_features_tfidf_256.csv')
    return pd.read_csv(path, usecols=['post'])['post'].tolist()


def _depseverity_ratings():
    """DepSeverity's depression rating (minimum/mild/moderate/severe) of each of its posts, by text key."""
    d = pd.read_csv(os.path.join(DATA, 'DepSeverity_Naseem2022', 'Reddit_depression_dataset.csv')).dropna()
    return {_key(clean_text(t)): lab.strip().lower() for t, lab in zip(d.text.astype(str), d.label)}


def _type_rows(conflicts=None):
    rows = []

    def add(texts, label, source, cap=None):
        texts = [clean_text(t) for t in texts]
        texts = [t for t in texts if len(t.split()) >= 5]
        if cap and len(texts) > cap:
            texts = pd.Series(texts).sample(cap, random_state=SEED).tolist()
        rows.extend({'text': t, 'type': TYPE_LABELS.index(label), 'severity': -1, 'source': source} for t in texts)

    sarkar = pd.read_csv(os.path.join(DATA, 'Sentiment Analysis for Mental Health by Suchintika Sarkar.csv'))
    sarkar = sarkar.dropna(subset=['statement', 'status'])
    by_status = {s: g['statement'].tolist() for s, g in sarkar.groupby('status')}
    patricia = pd.read_csv(os.path.join(DATA, 'Mental Health Data (Anxiety) by Michelle Belice Patricia.csv'))['post'].dropna().tolist()

    # DepSeverity's posts come from the Dreaddit stress data, and most of them are also in Sarkar's data,
    # mainly as Stress. DepSeverity's annotators rated many of those as depressed, which taught earlier runs
    # that everyday descriptions of depression mean "Stress". Where the two disagree, a post rated moderate or
    # severe depression is trained as Depression, and one rated mild is left out as ambiguous.
    ratings = _depseverity_ratings()
    as_depression = []
    counts = conflicts if conflicts is not None else {}

    def resolve(texts, status):
        kept = []
        for t in texts:
            rating = ratings.get(_key(clean_text(t)))
            if rating in ('moderate', 'severe'):
                as_depression.append(t)
                note = f'{status} rated {rating}: trained as Depression'
            elif rating == 'mild':
                note = f'{status} rated mild: left out'
            else:
                kept.append(t)
                continue
            counts[note] = counts.get(note, 0) + 1
        return kept

    stress = resolve(by_status['Stress'], 'Stress')
    normal = resolve(by_status['Normal'], 'Normal')

    # Normal: a few short everyday statements plus long non-clinical forum posts, so that
    # length alone does not separate Normal from the clinical classes.
    add(normal, 'Normal', 'Sarkar', cap=1000)
    for forum in (('fitness', '2018'), ('parenting', '2018'), ('meditation', '2018'), ('teaching', 'pre')):
        add(_low(*forum), 'Normal', f'Low:{forum[0]}', cap=600)

    add(as_depression, 'Depression', 'Sarkar+DepSeverity')
    add(by_status['Depression'], 'Depression', 'Sarkar', cap=PER_TYPE_CAP - len(as_depression))
    add(by_status['Anxiety'], 'Anxiety', 'Sarkar', cap=2200)
    add(patricia, 'Anxiety', 'Patricia:healthanxiety', cap=PER_TYPE_CAP - 2200)
    add(stress, 'Stress', 'Sarkar', cap=PER_TYPE_CAP)
    add(by_status['Suicidal'], 'Suicidal risk', 'Sarkar', cap=PER_TYPE_CAP)
    add(by_status['Bipolar'], 'Bipolar', 'Sarkar', cap=1800)
    add(_low('bipolarreddit', 'pre'), 'Bipolar', 'Low:bipolarreddit', cap=PER_TYPE_CAP - 1800)
    add(by_status['Personality disorder'], 'Personality disorder', 'Sarkar', cap=1000)
    add(_low('bpd', '2018'), 'Personality disorder', 'Low:bpd', cap=PER_TYPE_CAP - 1000)
    add(_low('ptsd', 'pre'), 'PTSD', 'Low:ptsd', cap=PER_TYPE_CAP)
    add(_low('EDAnonymous', 'pre'), 'Eating disorder', 'Low:EDAnonymous', cap=PER_TYPE_CAP)
    add(_low('addiction', 'pre'), 'Substance use', 'Low:addiction', cap=PER_TYPE_CAP // 2)
    add(_low('alcoholism', 'pre'), 'Substance use', 'Low:alcoholism', cap=PER_TYPE_CAP // 2)
    add(_low('adhd', '2018'), 'ADHD', 'Low:adhd', cap=PER_TYPE_CAP)
    add(_low('autism', 'pre'), 'Autism', 'Low:autism', cap=PER_TYPE_CAP)
    add(_low('schizophrenia', 'pre'), 'Psychosis', 'Low:schizophrenia', cap=PER_TYPE_CAP)
    return pd.DataFrame(rows)


def _severity_frames():
    def frame(texts, labels, source):
        df = pd.DataFrame({'text': [clean_text(t) for t in texts], 'severity': labels})
        df = df[df.text.str.split().str.len() >= 5]
        df['type'] = -1
        df['source'] = source
        return df

    dep_sev = pd.read_csv(os.path.join(DATA, 'DepSeverity_Naseem2022', 'Reddit_depression_dataset.csv')).dropna()
    sev_map = {'minimum': 0, 'mild': 1, 'moderate': 2, 'severe': 3}
    ds = frame(dep_sev.text, dep_sev.label.map(sev_map), 'DepSeverity')

    sign_map = {'not depression': 0, 'moderate': 2, 'severe': 3}

    def depsign(split, text_col, label_col):
        d = pd.read_csv(os.path.join(DATA, 'DepSign_LTEDI2022', f'{split}.tsv'), sep='\t').dropna(subset=[text_col, label_col])
        return frame(d[text_col], d[label_col].str.strip().str.lower().map(sign_map), f'DepSign:{split}')

    sign_train = depsign('train', 'Text_data', 'Label')
    # DepSign is mostly "moderate"; cap it so Minimal and Severe are not drowned out
    moderate = sign_train[sign_train.severity == 2]
    sign_train = pd.concat([sign_train[sign_train.severity != 2], moderate.sample(min(len(moderate), 2500), random_state=SEED)])
    return ds, sign_train, depsign('dev', 'Text data', 'Label'), depsign('test', 'text data', 'Class labels')


def _dedupe(df, label_col):
    df = df.copy()
    df['key'] = df.text.map(_key)
    conflicted = df.groupby('key')[label_col].nunique()
    df = df[~df.key.isin(conflicted[conflicted > 1].index)]
    return df.drop_duplicates('key')


def build():
    conflicts = {}
    types = _dedupe(_type_rows(conflicts), 'type')
    t_train, t_rest = train_test_split(types, test_size=0.2, stratify=types.type, random_state=SEED)
    t_val, t_test = train_test_split(t_rest, test_size=0.5, stratify=t_rest.type, random_state=SEED)

    dep_sev, sign_train, sign_dev, sign_test = _severity_frames()
    dep_sev = _dedupe(dep_sev, 'severity')
    s_train, s_rest = train_test_split(dep_sev, test_size=0.2, stratify=dep_sev.severity, random_state=SEED)
    s_val, s_test = train_test_split(s_rest, test_size=0.5, stratify=s_rest.severity, random_state=SEED)

    train = pd.concat([t_train, s_train, _dedupe(sign_train, 'severity')])
    val = pd.concat([t_val, s_val, _dedupe(sign_dev, 'severity')])
    test = pd.concat([t_test, s_test, _dedupe(sign_test, 'severity')])

    # No text may appear in both training and evaluation data
    train_keys = set(train.key)
    val = val[~val.key.isin(train_keys)]
    test = test[~test.key.isin(train_keys) & ~test.key.isin(set(val.key))]

    os.makedirs(OUT, exist_ok=True)
    summary = {'type_labels': TYPE_LABELS, 'severity_labels': SEVERITY_LABELS,
               'sarkar_posts_rated_by_depseverity': dict(sorted(conflicts.items()))}
    for name, df in (('train', train), ('val', val), ('test', test)):
        df = df.sample(frac=1, random_state=SEED)[['text', 'type', 'severity', 'source']]
        df.to_csv(os.path.join(OUT, f'{name}.csv'), index=False)
        summary[name] = {
            'rows': len(df),
            'type': {TYPE_LABELS[i]: int(n) for i, n in df[df.type >= 0].type.value_counts().sort_index().items()},
            'severity': {SEVERITY_LABELS[i]: int(n) for i, n in df[df.severity >= 0].severity.value_counts().sort_index().items()},
            'sources': {k: int(v) for k, v in df.source.value_counts().items()},
        }
    with open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2)
    return summary


if __name__ == '__main__':
    s = build()
    for name in ('train', 'val', 'test'):
        print(name, s[name]['rows'], 'rows')
        print('  type:', s[name]['type'])
        print('  severity:', s[name]['severity'])
