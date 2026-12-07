"""
How often does the counselor see more than one type, and what are the two most likely types?

Descriptive check on the held-out test split (type rows), with the same prediction as evaluate_profiler.py
(first max_len tokens, as in training), so it matches the top-2 accuracy in evaluation.json. Nothing is chosen or
tuned from it. The standards engine cannot be run here (the split holds cleaned text without punctuation), so only
the probability rule for showing a type (15% or more) is measured.

Run: webapp/venv/Scripts/python.exe -I webapp/backend/top2_check.py
Writes models/mindvision_profiler_v2/top2_check.json
"""
import json
import os
import sys
from collections import Counter

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import pandas as pd

from evaluate_profiler import MODEL_DIR, batch_predict
from profiling_data import OUT as DATA_DIR
from risk_analyzer import RiskAnalyzer

SHOWN = 0.15  # a type is shown to the counselor from this probability (clinical_standards.build_profile)
EXAMPLE = ("For the past month I have felt down nearly every day and I've lost interest in the things I used to enjoy. "
           "I feel tired all the time and I can't concentrate at work. I also worry constantly about everything and I "
           "can't stop or control the worrying. I feel restless and on edge, and I get irritable over small things.")


def share(mask):
    return {'n': int(mask.sum()), 'share': round(float(mask.mean()), 4)}


def main():
    analyzer = RiskAnalyzer(MODEL_DIR)
    assert analyzer.model is not None, 'trained model not found'
    T = analyzer.type_labels
    test = pd.read_csv(os.path.join(DATA_DIR, 'test.csv'))
    test = test[test.type.values >= 0].reset_index(drop=True)
    prob, _ = batch_predict(analyzer, test.text.astype(str).tolist())
    y = test.type.values
    order = np.argsort(-prob, axis=1)
    first, second = order[:, 0], order[:, 1]
    p1 = prob[np.arange(len(y)), first]
    p2 = prob[np.arange(len(y)), second]
    shown = (prob >= SHOWN).sum(axis=1)

    right1 = first == y
    right2_only = (second == y) & ~right1
    out = {
        'model_version': analyzer.meta.get('version'),
        'test_type_rows': int(len(y)),
        'top1_accuracy': round(float(right1.mean()), 4),
        'top2_accuracy': round(float((right1 | (second == y)).mean()), 4),
        'posts_with_2plus_types_shown': share(shown >= 2),
        'posts_with_3plus_types_shown': share(shown >= 3),
        'second_type_probability_median': round(float(np.median(p2)), 4),
        'first_type_probability_median': round(float(np.median(p1)), 4),
        'true_type_second': share(right2_only),
        'true_type_second_and_shown': {
            'n': int((right2_only & (p2 >= SHOWN)).sum()),
            'share_of_true_type_second': round(float((right2_only & (p2 >= SHOWN)).sum() / max(right2_only.sum(), 1)), 4),
        },
    }
    pairs = Counter(tuple(sorted((T[a], T[b]))) for a, b, s in zip(first, second, p2) if s >= SHOWN)
    out['most_common_shown_pairs'] = [{'pair': list(k), 'posts': v} for k, v in pairs.most_common(8)]
    when_second = Counter((T[t], T[f]) for t, f, m in zip(y, first, right2_only) if m)
    out['true_type_second_most_common'] = [{'true_type': k[0], 'first_type': k[1], 'posts': v}
                                           for k, v in when_second.most_common(8)]
    # A hand-written test journal that describes depression and anxiety symptoms together, through the full
    # analysis the app runs (model windows + standards engine), to show how two types are graded separately.
    res = analyzer.analyze_journal(EXAMPLE)
    out['example_journal'] = {
        'text': EXAMPLE,
        'overall_tier': res['level'],
        'primary_type': res['primary_type'],
        'shown_types': [{'type': p['type'], 'probability': p['probability'], 'tier': p['tier'],
                         'standard_level': p['standard_level'],
                         'evidence_items': [e['item'] for e in p['evidence']]} for p in res['profile']['profiles']],
    }
    path = os.path.join(MODEL_DIR, 'top2_check.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))
    print('saved', path)


if __name__ == '__main__':
    main()
