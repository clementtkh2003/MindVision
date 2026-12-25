"""
Shared command-line options of the evaluation scripts, so a candidate model can be scored where it sits,
before anything is deployed:
  --model=<dir>   model folder (default: the deployed models/mindvision_profiler_v2)
  --data=<dir>    split folder (default since 13 Dec 2026: dataset/processed_types_v3, Normal + the 8 issues, type
                  rows only); its summary.json 'type_labels' gives the type list, else the 13 types of profiling_data
For a model that is not the deployed one, the suicide review cut-off chosen for it on its own validation split
(<model>/suicide_review_cutoff.json, choose_suicide_cutoff.py) replaces SUICIDE_REVIEW_PROBABILITY, because that is
the value it would be deployed with.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEPLOYED = os.path.join(HERE, 'models', 'mindvision_profiler_v2')


def option(name, default=None):
    for a in sys.argv[1:]:
        if a.startswith(f'--{name}='):
            return a.split('=', 1)[1]
    return default


def model_dir():
    return os.path.abspath(option('model', DEPLOYED))


def is_deployed(path):
    return os.path.normcase(os.path.abspath(path)) == os.path.normcase(DEPLOYED)


def data_dir():
    return os.path.abspath(option('data', os.path.join(os.path.dirname(os.path.dirname(HERE)), 'dataset', 'processed_types_v3')))


def data_type_labels(path):
    """The data folder's own type list (summary.json 'type_labels'), else the 13 types of profiling_data."""
    summary = os.path.join(path, 'summary.json')
    if os.path.exists(summary):
        with open(summary, encoding='utf-8') as f:
            labels = json.load(f).get('type_labels')
        if labels:
            return list(labels)
    from profiling_data import TYPE_LABELS
    return list(TYPE_LABELS)


def apply_suicide_cutoff(path):
    """Set clinical_standards.SUICIDE_REVIEW_PROBABILITY to the cut-off chosen for a candidate model; returns it."""
    import clinical_standards as cs
    chosen = os.path.join(path, 'suicide_review_cutoff.json')
    if not is_deployed(path):
        assert os.path.exists(chosen), f'run choose_suicide_cutoff.py --model={path} first'
        with open(chosen, encoding='utf-8') as f:
            cs.SUICIDE_REVIEW_PROBABILITY = float(json.load(f)['chosen']['cutoff'])
    return cs.SUICIDE_REVIEW_PROBABILITY
