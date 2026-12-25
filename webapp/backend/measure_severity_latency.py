"""Time the full journal analysis with and without run 6's depression severity (19 Dec 2026), back to back in one
process: the three latency texts of measure_profiler.py plus the Figure 5.2a journal, 50 runs each after a warm-up,
alternating the two settings run by run so both see the same machine state. Only a journal whose most likely type is
Depression runs the severity model; the others are timed as a check that they cost nothing extra.
Run: webapp/venv/Scripts/python.exe -I webapp/backend/measure_severity_latency.py
Writes models/mindvision_profiler_v2/severity_run6/latency.json."""
import json
import os
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np

from measure_profiler import LATENCY_TEXTS
from risk_analyzer import RiskAnalyzer

TEXTS = dict(LATENCY_TEXTS)
TEXTS['Figure 5.2a journal (66 words)'] = (
    "For the past three weeks I have felt down almost every day and nothing I used to enjoy interests me anymore. I am "
    "exhausted all the time, I barely sleep and I keep thinking I am a failure. I also worry constantly about "
    "everything and I cannot stop the worrying, my heart races and I feel restless. I have stopped going to my classes "
    "because I cannot concentrate.")
RUNS = 50


def stats(ms):
    a = np.array(ms)
    return {'mean_ms': round(float(a.mean()), 2), 'min_ms': round(float(a.min()), 2), 'max_ms': round(float(a.max()), 2),
            'p95_ms': round(float(np.percentile(a, 95)), 2)}


def main():
    ra = RiskAnalyzer()
    reader = ra.severity
    assert reader is not None, 'the severity model did not load'
    out = {'date': datetime.now().isoformat(timespec='seconds'), 'runs': RUNS, 'texts': {}}
    for name, text in TEXTS.items():
        for on in (True, False):            # warm-up of both paths
            ra.severity = reader if on else None
            ra.analyze_journal(text)
        with_sev, without = [], []
        for _ in range(RUNS):
            for on, bucket in ((True, with_sev), (False, without)):
                ra.severity = reader if on else None
                t0 = time.perf_counter()
                r = ra.analyze_journal(text)
                bucket.append((time.perf_counter() - t0) * 1000)
        ra.severity = reader
        r = ra.analyze_journal(text)
        out['texts'][name] = {'primary_type': r['primary_type'], 'severity': r['severity'] and r['severity']['level'],
                              'triage_level': r['level'], 'with_severity': stats(with_sev),
                              'types_only': stats(without)}
        print(name, json.dumps(out['texts'][name]))
    path = os.path.join(HERE, 'models', 'mindvision_profiler_v2', 'severity_run6', 'latency.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', path)


if __name__ == '__main__':
    main()
