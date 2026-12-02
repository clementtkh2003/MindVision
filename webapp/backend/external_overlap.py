"""
Removes posts from the external validation sets that also appear in any training source.

Every training source is compared in full (all of Sarkar, the 13 Low et al. files, Patricia, DepSeverity and
DepSign), not only the rows that were sampled for training. A post is dropped when
  - its text (with or without its title) equals a training text after cleaning, or
  - at least 20% of its 12-word sequences appear in the training sources (reposts, edited copies, quotes).
Exact repeats inside each validation set are dropped too.

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/external_overlap.py
Reads  "Testing Dataset/External validation/"; writes clean/*.csv and overlap_report.json there.
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd

from profiling_data import DATA, LOW, OUT, ROOT, _key  # noqa: E402
from text_cleaning import clean_text  # noqa: E402

BASE = os.path.join(ROOT, 'Testing Dataset', 'External validation')
CLEAN = os.path.join(BASE, 'clean')
N = 12              # words per sequence
SHARE = 0.20        # share of sequences that marks a copy
MIN_KEY = 15        # characters; shorter texts are too generic to call a copy


def words(text):
    return clean_text(str(text)).lower().split()


def shingles(w):
    return [hash(tuple(w[i:i + N])) for i in range(len(w) - N + 1)]


def training_texts():
    sar = pd.read_csv(os.path.join(DATA, 'Sentiment Analysis for Mental Health by Suchintika Sarkar.csv'))
    yield 'Sarkar', sar.statement.dropna()
    yield 'Patricia', pd.read_csv(os.path.join(DATA, 'Mental Health Data (Anxiety) by Michelle Belice Patricia.csv'))['post'].dropna()
    for f in sorted(os.listdir(LOW)):
        if f.endswith('.csv'):
            yield 'Low', pd.read_csv(os.path.join(LOW, f), usecols=['post'])['post'].dropna()
    yield 'DepSeverity', pd.read_csv(os.path.join(DATA, 'DepSeverity_Naseem2022', 'Reddit_depression_dataset.csv')).text.dropna()
    for split, col in (('train', 'Text_data'), ('dev', 'Text data'), ('test', 'text data')):
        yield 'DepSign', pd.read_csv(os.path.join(DATA, 'DepSign_LTEDI2022', f'{split}.tsv'), sep='\t')[col].dropna()
    for split in ('train', 'val', 'test'):
        yield 'model splits', pd.read_csv(os.path.join(OUT, f'{split}.csv')).text.dropna()


def load_external():
    m = pd.read_csv(os.path.join(BASE, 'HasanSaquer2025', 'multi_class_mental_labeled_test.csv'), usecols=['Title', 'Content', 'Label'])
    names = {'control', 'adhd', 'anxiety', 'bipolar', 'depression', 'cptsd', 'schizophrenia'}
    broken = ~m.Label.astype(str).str.lower().isin(names) | m.Content.isna()      # rows split by a stray comma
    m = m[~broken].assign(title=lambda d: d.Title.fillna(''), body=lambda d: d.Content, label=lambda d: d.Label.str.lower())
    s = pd.read_csv(os.path.join(BASE, 'HasanSaquer2025', 'suicidality_labeled_test.csv'))
    s = s.dropna(subset=['Content', 'Label']).assign(title=lambda d: d.Title.fillna(''), body=lambda d: d.Content, label=lambda d: d.Label)
    c = pd.read_csv(os.path.join(BASE, 'CounselChat', '20220401_counsel_chat.csv'))
    c = c.groupby('questionID').agg(title=('questionTitle', 'first'), body=('questionText', 'first'),
                                    label=('topic', lambda t: '|'.join(sorted(set(t.dropna()))))).reset_index()
    c = c.assign(body=c.body.fillna(''), title=c.title.fillna(''))
    d = pd.read_excel(os.path.join(BASE, 'SAD_Mauriello2021', 'extracted', 'SAD_v1.xlsx'))
    d = d.dropna(subset=['sentence', 'is_stressor']).assign(title='', body=lambda x: x.sentence.astype(str),
                                                           label=lambda x: x.is_stressor.astype(int).astype(str))
    keep = ['title', 'body', 'label']
    return {'hasan_multiclass': (m[keep], int(broken.sum())), 'hasan_suicidality': (s[keep], 0), 'counselchat': (c[keep], 0),
            'sad': (d[keep + ['is_stressor_conf', 'top_label', 'avg_severity', 'Source']], 0)}


def main():
    ext = load_external()
    for name, (df, broken) in ext.items():
        print(f'{name}: {len(df)} rows ({broken} broken rows left out)', flush=True)

    keys, parts, counts = {}, [], {}
    for source, texts in training_texts():
        buf = []
        for t in texts.astype(str):
            w = words(t)
            keys.setdefault(_key(' '.join(w)), source)
            buf.extend(shingles(w))
        parts.append(np.unique(np.array(buf, dtype=np.int64)))
        counts[source] = counts.get(source, 0) + len(texts)
        print(f'  indexed {source}: {len(texts)} texts', flush=True)
    index = np.unique(np.concatenate(parts))
    del parts
    print(f'training index: {len(keys):,} texts, {len(index):,} sequences of {N} words', flush=True)

    os.makedirs(CLEAN, exist_ok=True)
    rep = {'training_texts_compared': counts, 'sequence_words': N, 'copy_share': SHARE, 'sets': {}}
    for name, (df, broken) in ext.items():
        drop, why = [], []
        for title, body in zip(df.title, df.body):
            both, only = words(f'{title} {body}'), words(body)
            src = next((keys[k] for k in (_key(' '.join(both)), _key(' '.join(only))) if len(k) >= MIN_KEY and k in keys), None)
            if src:
                drop.append(True); why.append(f'same text: {src}')
                continue
            sh = shingles(both)
            if sh:
                a = np.array(sh, dtype=np.int64)
                pos = np.minimum(np.searchsorted(index, a), len(index) - 1)
                if (index[pos] == a).mean() >= SHARE:
                    drop.append(True); why.append('shared sequences')
                    continue
            drop.append(False); why.append('')
        df = df.assign(drop=drop, why=why)
        kept = df[~df['drop']].drop(columns=['drop', 'why'])
        k = (kept.title + ' ' + kept.body).map(lambda t: _key(clean_text(t)))
        conflict = kept.groupby(k).label.transform('nunique') > 1          # same text, two labels
        dup = k.duplicated() | conflict
        kept = kept[~dup]
        kept.to_csv(os.path.join(CLEAN, f'{name}.csv'), index=False)
        rep['sets'][name] = {'rows': int(len(df)), 'broken_rows_left_out': broken,
                             'overlap_removed': int(df['drop'].sum()),
                             'overlap_by_reason': df[df['drop']].why.value_counts().to_dict(),
                             'overlap_by_label': df[df['drop']].label.value_counts().head(12).to_dict(),
                             'repeats_or_conflicts_removed': int(dup.sum()), 'kept': int(len(kept)),
                             'kept_by_label': kept.label.value_counts().head(40).to_dict()}
        print(name, json.dumps(rep['sets'][name]), flush=True)
    with open(os.path.join(BASE, 'overlap_report.json'), 'w', encoding='utf-8') as f:
        json.dump(rep, f, indent=2)


if __name__ == '__main__':
    main()
