"""
Training data for the 8-issue profiling model (run 8): run 6's data with only Normal and the 8 issues.

MindVision profiles 8 issues since 8 Dec 2026 (clinical_standards.ISSUES). Run 8 is trained like run 6
(one DistilBERT encoder, a type head and a severity head) on run 6's own splits
(dataset/processed_profiler_v2_sev), with these changes only:
  - the type head has 9 outputs: Normal + the 8 issues, in clinical_standards.MODEL_TYPES order;
  - posts of the 4 dropped types (Personality disorder, Eating disorder, ADHD, Autism) are left out;
    a dropped-type row that also has an expert severity keeps that severity with no type (-1).
Every other row keeps its split, text, severity and source, so run 6 and run 8 can be compared on the
same validation posts; column old_row is the row's position in run 6's file.

  webapp/venv/Scripts/python.exe -I webapp/backend/build_8issue_data.py
  -> dataset/processed_profiler_v2_8issues/{train,val,test}.csv and summary.json (with type_labels)
"""
import json
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clinical_standards import MODEL_TYPES  # noqa: E402
from profiling_data import SEVERITY_LABELS, TYPE_LABELS  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, 'dataset', 'processed_profiler_v2_sev')
OUT = os.path.join(ROOT, 'dataset', 'processed_profiler_v2_8issues')
NEW_INDEX = {TYPE_LABELS.index(t): i for i, t in enumerate(MODEL_TYPES)}   # old 13-type index -> new 9-type index
DROPPED = [t for t in TYPE_LABELS if t not in MODEL_TYPES]


def convert(df):
    df = df.copy()
    df['old_row'] = range(len(df))
    dropped_type = df.type.ge(0) & ~df.type.isin(list(NEW_INDEX))
    left_out = dropped_type & df.severity.lt(0)
    severity_kept = dropped_type & df.severity.ge(0)
    df = df[~left_out].copy()
    df['type'] = df.type.map(lambda t: NEW_INDEX.get(int(t), -1) if t >= 0 else -1).astype(int)
    return df, int(left_out.sum()), int(severity_kept.sum())


def main():
    os.makedirs(OUT, exist_ok=True)
    summary = {'based_on': 'processed_profiler_v2_sev', 'type_labels': MODEL_TYPES, 'severity_labels': SEVERITY_LABELS,
               'dropped_types': DROPPED}
    for name in ('train', 'val', 'test'):
        src = pd.read_csv(os.path.join(SRC, f'{name}.csv'))
        df, left_out, severity_kept = convert(src)
        df.to_csv(os.path.join(OUT, f'{name}.csv'), index=False)
        summary[name] = {
            'rows': len(df), 'rows_before': len(src),
            'dropped_type_rows_left_out': left_out,
            'dropped_type_rows_kept_for_severity_only': severity_kept,
            'type': {MODEL_TYPES[i]: int(n) for i, n in df[df.type >= 0].type.value_counts().sort_index().items()},
            'severity': {SEVERITY_LABELS[i]: int(n) for i, n in df[df.severity >= 0].severity.value_counts().sort_index().items()},
        }
    with open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
