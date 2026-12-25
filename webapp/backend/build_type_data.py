"""
Type-only training data (run 13, 14 Dec 2026): Normal + the 8 issues, with no severity rows or column.

Since 14 Dec 2026 MindVision reads only the probability of each type (the user's choice): the severity output and
its training data (DepSeverity, DepSign) are no longer used, and both datasets were moved to the archive
(D:\\Project Development\\MindVision_archive_20261202\\datasets_severity).
This script takes the type rows of dataset/processed_profiler_v2_8issues (run 6's splits minus the 4 dropped types,
build_8issue_data.py) and writes them without the severity column, so the split of every post stays as in runs 6-12
and the test split stays held out.

The type labels are those profiling_data.py gave: they include its one-time correction of Sarkar's Stress/Normal posts
from DepSeverity's ratings (posts rated moderate/severe trained as Depression, mild ones left out, see
_type_rows). That correction is part of the labels; DepSeverity's text and levels are not in this data.

Run:    webapp/venv/Scripts/python.exe -I webapp/backend/build_type_data.py
Writes: dataset/processed_types_v3/{train,val,test}.csv (text, type, source, old_row where the source has it) and
        summary.json (type_labels in output order, counts per split, type and source)
"""
import json
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, 'dataset', 'processed_profiler_v2_8issues')
OUT = os.path.join(ROOT, 'dataset', 'processed_types_v3')


def main():
    with open(os.path.join(SRC, 'summary.json'), encoding='utf-8') as f:
        src_summary = json.load(f)
    labels = src_summary['type_labels']
    os.makedirs(OUT, exist_ok=True)
    summary = {'based_on': 'processed_profiler_v2_8issues', 'type_labels': labels,
               'note': 'type rows only; no severity rows or column (severity removed from MindVision on 14 Dec 2026)'}
    for split in ('train', 'val', 'test'):
        d = pd.read_csv(os.path.join(SRC, f'{split}.csv'))
        rows_before = len(d)
        d = d[d.type >= 0].reset_index(drop=True)
        assert d.type.between(0, len(labels) - 1).all(), f'{split}: type index outside the {len(labels)} labels'
        d['type'] = d.type.astype(int)
        keep = [c for c in ('text', 'type', 'source', 'old_row') if c in d.columns]
        d[keep].to_csv(os.path.join(OUT, f'{split}.csv'), index=False)
        summary[split] = {'rows': len(d), 'severity_rows_left_out': rows_before - len(d),
                          'type': {labels[k]: int(v) for k, v in d.type.value_counts().sort_index().items()},
                          'sources': {k: int(v) for k, v in d.source.value_counts().items()}}
        print(f'{split}: {len(d)} type rows ({rows_before - len(d)} severity rows left out)')
    with open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=1)
    print('wrote', OUT)


if __name__ == '__main__':
    sys.exit(main())
