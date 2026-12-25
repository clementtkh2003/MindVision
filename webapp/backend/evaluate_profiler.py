"""
Evaluation of a MindVision profiling model on the held-out test split (types only; numbers for the report come from here).

  Held-out test split (from training, never used to choose anything): type accuracy, macro-F1, top-2, per class,
  confusion matrix and accuracy by source, over the data folder's types (Normal + the 8 issues by default). Each post
  is read as every run has been read here: its first max_len tokens, batched. The app's own reading (overlapping
  windows over the whole post, risk_analyzer.predict_types) is reported as well ('app_path').

Since 13 Dec 2026 MindVision has no severity (the user's choice): the severity figures, the DepSign official test,
the Hossain 6-class set, the Gaur (2019) C-SSRS users and the old 3-level model comparison were removed from this
script (the last three had not been used for testing since 10 Dec 2026). The version that scored them is in
D:\\Project Development\\MindVision_archive_20261202\\severity_removal_20261213\\code_before.

Run: webapp/venv/Scripts/python.exe -I webapp/backend/evaluate_profiler.py [--model=<dir>] [--data=<dir>] [--out=<file>]
Writes <model>/evaluation.json (default model: models/mindvision_profiler_v2; --out gives another name or path).
--data scores another split folder's test.csv with that folder's type list (default dataset/processed_types_v3). A
model with more type outputs than the data has (run 6's 13) is read through the data's types only, as the app reads it.
"""
import json
import os
import sys
import time

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

from risk_analyzer import RiskAnalyzer
from script_options import data_dir, data_type_labels, model_dir, option
from text_cleaning import clean_text

MODEL_DIR, DATA_DIR = model_dir(), data_dir()
OUT_JSON = os.path.join(MODEL_DIR, option('out', 'evaluation.json'))


def batch_predict(analyzer, texts, batch=32):
    """Type probabilities for the first max_len tokens of each text (as in training).
    An ensemble: the members' mean type probabilities (each with its own max_len)."""
    if getattr(analyzer, 'members', None):
        return np.mean([batch_predict(m, texts, batch) for m in analyzer.members], axis=0)
    t_all = []
    for i in range(0, len(texts), batch):
        enc = analyzer.tokenizer([clean_text(t) for t in texts[i:i + batch]], truncation=True, padding=True,
                                 max_length=analyzer.max_len, return_tensors='tf')
        hidden = analyzer.model(input_ids=enc['input_ids'], attention_mask=enc['attention_mask'],
                                training=False).last_hidden_state[:, 0].numpy()
        h = np.maximum(hidden @ analyzer.heads['pre_W'] + analyzer.heads['pre_b'], 0.0)
        t_all.append(tf.nn.softmax(h @ analyzer.heads['type_W'] + analyzer.heads['type_b']).numpy())
    return np.concatenate(t_all)


def report(y_true, y_pred, labels):
    return {
        'n': int(len(y_true)),
        'accuracy': round(float(accuracy_score(y_true, y_pred)), 4),
        'macro_f1': round(float(f1_score(y_true, y_pred, average='macro', labels=list(range(len(labels))), zero_division=0)), 4),
        'per_class': {labels[i]: {k: round(float(v), 4) for k, v in m.items()} for i, m in enumerate(
            [classification_report(y_true, y_pred, labels=list(range(len(labels))), output_dict=True, zero_division=0)[str(i)]
             for i in range(len(labels))])},
        'confusion': confusion_matrix(y_true, y_pred, labels=list(range(len(labels)))).tolist(),
    }


def scored(test, prob, labels):
    y = test.type.values
    out = report(y, prob.argmax(1), labels)
    out['top2_accuracy'] = round(float(np.mean([t in np.argsort(-p)[:2] for t, p in zip(y, prob)])), 4)
    out['accuracy_by_source'] = {src: round(float(accuracy_score(y[g.index], prob[g.index].argmax(1))), 4)
                                 for src, g in test.groupby('source')}
    return out


def main():
    started = time.time()
    analyzer = RiskAnalyzer(MODEL_DIR)
    assert analyzer.model is not None, 'trained model not found'
    T = data_type_labels(DATA_DIR)
    missing = [t for t in T if t not in analyzer.type_labels]
    assert not missing, f'the model has no output for {missing}'
    cols = [list(analyzer.type_labels).index(t) for t in T]    # the data's types only, in the data's order
    out = {'model': MODEL_DIR, 'model_version': analyzer.model_version, 'data': DATA_DIR, 'type_labels': T,
           'type_outputs_read': f'{len(T)} of {len(analyzer.type_labels)} model outputs'}

    test = pd.read_csv(os.path.join(DATA_DIR, 'test.csv'))
    test = test[test.type >= 0].reset_index(drop=True)
    texts = test.text.astype(str).tolist()
    out['test_type'] = scored(test, batch_predict(analyzer, texts)[:, cols], T)
    print(f"[1] test split, first {analyzer.max_len} tokens (n={len(test)}): type accuracy {out['test_type']['accuracy']}, "
          f"macro-F1 {out['test_type']['macro_f1']}, top-2 {out['test_type']['top2_accuracy']}", flush=True)

    t0, app = time.time(), []
    for text in texts:
        p, _ = analyzer.predict_types(text)     # the split holds cleaned text already
        app.append([p[t] for t in T])
    out['app_path'] = scored(test, np.array(app), T)
    out['app_path']['seconds_per_text'] = round((time.time() - t0) / len(texts), 4)
    print(f"[2] test split, app path (windows over the whole post): type accuracy {out['app_path']['accuracy']}, "
          f"macro-F1 {out['app_path']['macro_f1']}, top-2 {out['app_path']['top2_accuracy']}", flush=True)

    out['minutes'] = round((time.time() - started) / 60, 1)
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', OUT_JSON)


if __name__ == '__main__':
    main()
