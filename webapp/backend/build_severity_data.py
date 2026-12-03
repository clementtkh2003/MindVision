"""
Training data for the severity-rebalanced candidate (run 6). Rule and reason: compare_severity_candidate.py.

Starts from run 4's files (dataset/processed_profiler_v2) and changes only severity rows:
  1. adds the DepSign training posts rated "moderate" that profiling_data.py's 2,500-post cap left out, after the same
     cleaning (text_cleaning.clean_text, at least 5 words) and de-duplication (_dedupe over the whole DepSign training
     file: texts with conflicting labels are dropped), skipping any text already in run 4's train, val or test file;
  2. moves two thirds of the DepSign development posts in run 4's validation file into training (stratified by level,
     seed 42). The rest of the validation file stays as validation, with column old_row = its row in run 4's file, so
     run 4's cached validation probabilities can be compared on exactly the same posts.
The test file is copied unchanged (profiling_data.py already removed every validation text from it).

Run:  webapp/venv/Scripts/python.exe -I webapp/backend/build_severity_data.py
Writes dataset/processed_profiler_v2_sev/{train,val,test}.csv and summary.json
"""
import json
import os
import shutil
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pandas as pd
from sklearn.model_selection import train_test_split

from profiling_data import DATA, OUT, SEED, SEVERITY_LABELS, TYPE_LABELS, _dedupe, _key  # noqa: E402
from text_cleaning import clean_text  # noqa: E402

NEW = os.path.join(os.path.dirname(OUT), 'processed_profiler_v2_sev')
COLS = ['text', 'type', 'severity', 'source']


def counts(df, col, labels):
    return {labels[i]: int(c) for i, c in df[df[col] >= 0][col].value_counts().sort_index().items()}


def main():
    old = {n: pd.read_csv(os.path.join(OUT, f'{n}.csv')) for n in ('train', 'val', 'test')}
    used = set()
    for df in old.values():
        used |= set(df.text.astype(str).map(_key))

    # 1. DepSign training posts rated moderate that the cap left out
    raw = pd.read_csv(os.path.join(DATA, 'DepSign_LTEDI2022', 'train.tsv'), sep='\t').dropna(subset=['Text_data', 'Label'])
    sign = pd.DataFrame({'text': [clean_text(t) for t in raw.Text_data],
                         'severity': raw.Label.str.strip().str.lower().map({'not depression': 0, 'moderate': 2, 'severe': 3})})
    sign = sign[sign.text.str.split().str.len() >= 5]
    sign['type'] = -1
    sign['source'] = 'DepSign:train'
    sign = _dedupe(sign, 'severity')
    extra = sign[(sign.severity == SEVERITY_LABELS.index('Moderate')) & ~sign.key.isin(used)][COLS]

    # 2. Two thirds of the DepSign development posts move from validation to training
    val = old['val'].copy()
    val['old_row'] = range(len(val))
    dev = val[val.source == 'DepSign:dev']
    moved, _ = train_test_split(dev, train_size=2 / 3, stratify=dev.severity, random_state=SEED)
    new_val = val[~val.old_row.isin(set(moved.old_row))]

    train = pd.concat([old['train'], extra, moved[COLS]]).sample(frac=1, random_state=SEED)
    clash = new_val.text.astype(str).map(_key).isin(set(train.text.astype(str).map(_key)))
    new_val = new_val[~clash]

    os.makedirs(NEW, exist_ok=True)
    train.to_csv(os.path.join(NEW, 'train.csv'), index=False)
    new_val.to_csv(os.path.join(NEW, 'val.csv'), index=False)
    shutil.copyfile(os.path.join(OUT, 'test.csv'), os.path.join(NEW, 'test.csv'))

    summary = {'based_on': os.path.basename(OUT), 'added_depsign_train_moderate_posts': int(len(extra)),
               'moved_depsign_dev_posts': counts(moved, 'severity', SEVERITY_LABELS),
               'validation_rows_dropped_as_duplicates_of_training': int(clash.sum())}
    for n, df in (('train', train), ('val', new_val), ('test', old['test'])):
        summary[n] = {'rows': int(len(df)), 'type': counts(df, 'type', TYPE_LABELS),
                      'severity': counts(df, 'severity', SEVERITY_LABELS),
                      'sources': {k: int(v) for k, v in df.source.value_counts().items()}}
    with open(os.path.join(NEW, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
