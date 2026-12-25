"""
Measurements of the deployed profiling engine for the report (Chapter 5 and 6):
  1. latency: 50 runs each on a 4-, 16- and 42-word journal (same protocol as the earlier model),
     for the model forward pass alone and for the full analyze_journal pipeline
  2. sample journals (Table 5.6): the type probabilities and triage outcome of six example entries
  3. leakage check: how many texts of the external test set also appear in the training data

Run: webapp/venv/Scripts/python.exe -I webapp/backend/measure_profiler.py [--model=<dir>] [--out=<file>]
Writes <model>/measurements.json, or --out (default model: models/mindvision_profiler_v2). Time two models back to back to compare them.
"""
import json
import os
import re
import sys
import time

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import pandas as pd

from profiling_data import OUT as DATA_DIR, ROOT
from risk_analyzer import RiskAnalyzer
from script_options import model_dir, option
from text_cleaning import clean_text

MODEL_DIR = model_dir()
OUT_FILE = os.path.abspath(option('out', os.path.join(MODEL_DIR, 'measurements.json')))
LATENCY_TEXTS = {
    'short (4 words)': 'I feel completely empty.',
    'medium (16 words)': "I really can't sleep, I keep worrying about everything and I feel tense all day long.",
    'long (42 words)': ("Lately I have been feeling down most days. I lost interest in my hobbies, I am always so tired "
                        "and I cannot concentrate at work. I keep thinking I let my family down and I do not "
                        "know how to fix it."),
}
SAMPLES = [
    "Had a productive day at work today, went for a run and feeling peaceful.",
    "Feeling very overwhelmed by exam deadlines. Can't sleep properly and my chest feels tight.",
    "I can't take this pain anymore. Everyone would be better off without me, I feel completely hopeless.",
    "Since the car accident I keep having flashbacks and nightmares. I avoid driving and I feel numb and detached.",
    "I binge and then make myself throw up about 5 times a week. I'm counting every calorie and I hate my body.",
    "I keep drinking way more than I planned. I tried to quit but I relapsed, the cravings are awful and I get the shakes without a drink.",
]


def stats(ms):
    ms = np.array(ms)
    return {'mean_ms': round(float(ms.mean()), 2), 'min_ms': round(float(ms.min()), 2),
            'max_ms': round(float(ms.max()), 2), 'p95_ms': round(float(np.percentile(ms, 95)), 2), 'n': int(len(ms))}


def main():
    out = {}
    analyzer = RiskAnalyzer(MODEL_DIR)
    assert analyzer.model is not None, 'trained model not found'

    # 1. latency
    lat = {}
    for name, text in LATENCY_TEXTS.items():
        assert len(text.split()) == int(re.search(r'\d+', name).group()), (name, len(text.split()))
        analyzer.predict_types(clean_text(text))
        analyzer.analyze_journal(text)
        model_ms, full_ms = [], []
        for _ in range(50):
            t = time.perf_counter()
            analyzer.predict_types(clean_text(text))
            model_ms.append((time.perf_counter() - t) * 1000)
        for _ in range(50):
            t = time.perf_counter()
            analyzer.analyze_journal(text)
            full_ms.append((time.perf_counter() - t) * 1000)
        lat[name] = {'model': stats(model_ms), 'full_pipeline': stats(full_ms)}
        print(f"[latency] {name}: model {lat[name]['model']['mean_ms']} ms, full {lat[name]['full_pipeline']['mean_ms']} ms")
    allm = [v['model']['mean_ms'] for v in lat.values()]
    allf = [v['full_pipeline']['mean_ms'] for v in lat.values()]
    lat['overall_mean'] = {'model_ms': round(float(np.mean(allm)), 2), 'full_pipeline_ms': round(float(np.mean(allf)), 2)}
    out['latency'] = lat

    # 2. sample journals
    samples = []
    for text in SAMPLES:
        r = analyzer.analyze_journal(text)
        samples.append({'text': text, 'types': r['profile']['types'], 'triage_level': r['level'],
                        'reason': r['reason'], 'crisis': r['crisis_flag']})
        print(f"[sample] {r['level'] or 'no case':8s} most likely {r['primary_type']}: {text[:60]}")
    out['samples'] = samples

    # 3. leakage: external test set vs training data (same normalised key as the data builder)
    key = lambda t: re.sub(r'[^a-z0-9]', '', str(t).lower())[:300]
    train = pd.read_csv(os.path.join(DATA_DIR, 'train.csv'))
    train_keys = set(train.text.map(key))
    ext = pd.read_csv(os.path.join(ROOT, 'Testing Dataset', 'Multiclass Social Media Dataset for Mental Health',
                                   'Mental_Health_6Class_Final_Cleaned.csv')).dropna(subset=['Text'])
    ext_keys = ext.Text.map(lambda t: key(clean_text(t)))
    overlap = int(ext_keys.isin(train_keys).sum())
    out['external_overlap'] = {'external_rows': int(len(ext)), 'also_in_training': overlap}
    print(f'[leakage] {overlap} of {len(ext)} external texts also appear in the training data')

    with open(OUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', OUT_FILE)


if __name__ == '__main__':
    main()
