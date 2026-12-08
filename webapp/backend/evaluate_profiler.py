"""
Evaluation of the MindVision profiling model v2 (all numbers for the report come from here).

  1. Held-out test split (from training): type and severity accuracy / macro-F1, per class
  2. DepSign official test set (LT-EDI 2022): severity head vs the old 3-level model on the same texts
  3. External check on the 6-class "Multiclass Social Media Dataset" (Testing Dataset folder)
  4. C-SSRS rules of the standards engine vs psychiatrist labels (Gaur et al., 2019; 500 users)

Run: webapp/venv/Scripts/python.exe -I webapp/backend/evaluate_profiler.py [--model=<dir>] [--data=<dir>] [--out=<file>]
Writes <model>/evaluation.json (default model: models/mindvision_profiler_v2; --out gives another name or path).
--data scores another split folder's test.csv with that folder's type list. A model with more type outputs than the
data has (run 6's 13 on the 8-issue split) is read through the data's types only, as the app reads it.
"""
import ast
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

import clinical_standards as cs
from profiling_data import OUT as V2_DIR, ROOT
from risk_analyzer import RiskAnalyzer
from script_options import data_dir, data_type_labels, model_dir, option
from text_cleaning import clean_text

MODEL_DIR, DATA_DIR = model_dir(), data_dir()
OUT_JSON = os.path.join(MODEL_DIR, option('out', 'evaluation.json'))
OLD_MODEL_DIR = os.path.join(HERE, 'models', 'bert_risk_model')
SEED = 42


def batch_predict(analyzer, texts, batch=32):
    """Type and severity probabilities for the first max_len tokens of each text (as in training)."""
    t_all, s_all = [], []
    for i in range(0, len(texts), batch):
        enc = analyzer.tokenizer([clean_text(t) for t in texts[i:i + batch]], truncation=True, padding=True,
                                 max_length=analyzer.max_len, return_tensors='tf')
        hidden = analyzer.model(input_ids=enc['input_ids'], attention_mask=enc['attention_mask'],
                                training=False).last_hidden_state[:, 0].numpy()
        h = np.maximum(hidden @ analyzer.heads['pre_W'] + analyzer.heads['pre_b'], 0.0)
        t_all.append(tf.nn.softmax(h @ analyzer.heads['type_W'] + analyzer.heads['type_b']).numpy())
        s_all.append(tf.nn.softmax(h @ analyzer.heads['severity_W'] + analyzer.heads['severity_b']).numpy())
    return np.concatenate(t_all), np.concatenate(s_all)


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


def main():
    started = time.time()
    out = {}
    analyzer = RiskAnalyzer(MODEL_DIR)
    assert analyzer.model is not None, 'trained model not found'
    S, T = analyzer.severity_labels, data_type_labels(DATA_DIR)
    missing = [t for t in T if t not in analyzer.type_labels]
    assert not missing, f'the model has no output for {missing}'
    cols = [list(analyzer.type_labels).index(t) for t in T]    # the data's types only, in the data's order
    out.update(model=MODEL_DIR, data=DATA_DIR, type_labels=T,
               type_outputs_read=f'{len(T)} of {len(analyzer.type_labels)} model outputs')

    # 1. Held-out test split
    test = pd.read_csv(os.path.join(DATA_DIR, 'test.csv'))
    t_prob, s_prob = batch_predict(analyzer, test.text.astype(str).tolist())
    t_prob = t_prob[:, cols]
    tr, sr = test.type.values >= 0, test.severity.values >= 0
    out['test_type'] = report(test.type.values[tr], t_prob[tr].argmax(1), T)
    out['test_type']['top2_accuracy'] = round(float(np.mean([y in np.argsort(-p)[:2] for y, p in zip(test.type.values[tr], t_prob[tr])])), 4)
    out['test_severity'] = report(test.severity.values[sr], s_prob[sr].argmax(1), S)
    by_source = {}
    for src, g in test[tr].groupby('source'):
        idx = g.index
        by_source[src] = round(float(accuracy_score(test.type.values[idx], t_prob[idx].argmax(1))), 4)
    out['test_type']['accuracy_by_source'] = by_source
    print(f"[1] test split: type accuracy {out['test_type']['accuracy']}, macro-F1 {out['test_type']['macro_f1']}, "
          f"top-2 {out['test_type']['top2_accuracy']}; severity accuracy {out['test_severity']['accuracy']}, "
          f"macro-F1 {out['test_severity']['macro_f1']}")

    # 2. DepSign official test: 3 classes (not depressed, moderate, severe)
    ds = test[test.source == 'DepSign:test'].reset_index(drop=True)
    sign_true = ds.severity.map({0: 0, 2: 1, 3: 2}).values
    _, ds_sev = batch_predict(analyzer, ds.text.astype(str).tolist())
    # The new head also has "Mild", which DepSign does not use; it is counted as "moderate" (nearest DepSign class)
    new_pred = np.array([{0: 0, 1: 1, 2: 1, 3: 2}[k] for k in ds_sev.argmax(1)])
    sign_labels = ['not depressed', 'moderate', 'severe']
    out['depsign_new'] = report(sign_true, new_pred, sign_labels)
    if os.path.exists(os.path.join(OLD_MODEL_DIR, 'tf_model.h5')):
        from transformers import AutoTokenizer, TFAutoModelForSequenceClassification
        old_tok = AutoTokenizer.from_pretrained(OLD_MODEL_DIR)
        old = TFAutoModelForSequenceClassification.from_pretrained(OLD_MODEL_DIR)
        # The old model was trained on raw text, so it gets each post as published, not the new cleaning
        raw = pd.read_csv(os.path.join(ROOT, 'dataset', 'DepSign_LTEDI2022', 'test.tsv'), sep='\t')['text data'].dropna()
        raw_by_clean = {}
        for t in raw.astype(str):
            raw_by_clean.setdefault(clean_text(t), t)
        old_texts = [raw_by_clean.get(t, t) for t in ds.text.astype(str)]
        out['depsign_old_raw_text_found'] = int(sum(t in raw_by_clean for t in ds.text.astype(str)))
        preds = []
        for i in range(0, len(ds), 32):
            enc = old_tok(old_texts[i:i + 32], truncation=True, padding=True, max_length=128, return_tensors='tf')
            preds.append(old(dict(enc), training=False).logits.numpy().argmax(1))
        # old labels: 0 Minimal, 1 Moderate, 2 Severe -> same order as DepSign's three classes
        out['depsign_old'] = report(sign_true, np.concatenate(preds), sign_labels)
    print(f"[2] DepSign test (n={len(ds)}): new severity macro-F1 {out['depsign_new']['macro_f1']}"
          + (f", old model macro-F1 {out['depsign_old']['macro_f1']}" if 'depsign_old' in out else ''))

    # 3. External 6-class dataset (not used in training)
    ext = pd.read_csv(os.path.join(ROOT, 'Testing Dataset', 'Multiclass Social Media Dataset for Mental Health',
                                   'Mental_Health_6Class_Final_Cleaned.csv')).dropna(subset=['Text', 'Emotion'])
    # Leave out any external text that also appears in the training data (same key as the data builder)
    import re
    key = lambda t: re.sub(r'[^a-z0-9]', '', str(t).lower())[:300]
    train_keys = set(pd.concat([pd.read_csv(os.path.join(d, 'train.csv')).text for d in {DATA_DIR, V2_DIR}]).map(key))
    before = len(ext)
    ext = ext[~ext.Text.map(lambda t: key(clean_text(t))).isin(train_keys)]
    ext = ext.drop_duplicates('Text')
    out['external_rows'] = {'total': int(before), 'after_removing_training_overlap_and_duplicates': int(len(ext))}
    ext = ext.groupby('Emotion', group_keys=False).apply(lambda g: g.sample(min(len(g), 400), random_state=SEED))
    e_prob, _ = batch_predict(analyzer, ext.Text.astype(str).tolist())
    e_prob = e_prob[:, cols]
    ext['pred'] = [T[i] for i in e_prob.argmax(1)]
    expected = {'Depression': 'Depression', 'Anxiety': 'Anxiety', 'Positive': 'Normal', 'Neutral': 'Normal'}
    ext_out = {}
    for emotion, g in ext.groupby('Emotion'):
        dist = g.pred.value_counts(normalize=True).round(3).head(4).to_dict()
        row = {'n': int(len(g)), 'top_predictions': dist}
        if emotion in expected:
            row['expected'] = expected[emotion]
            row['recall'] = round(float((g.pred == expected[emotion]).mean()), 4)
        ext_out[emotion] = row
    out['external_6class'] = ext_out
    print('[3] external dataset recall: ' + ', '.join(f"{k} -> {v['expected']}: {v['recall']}" for k, v in ext_out.items() if 'recall' in v))

    # 4. C-SSRS rules vs psychiatrist labels
    g = pd.read_csv(os.path.join(ROOT, 'dataset', 'Reddit_CSSRS_Gaur2019', '500_Reddit_users_posts_labels.csv'))
    attempt = cs.P(r"\b(?:tried|attempted|attempting)\s+(?:to\s+)?(?:kill myself|suicide|end (?:it|my life)|take my (?:own\s+)?life|overdose|hang myself)\b",
                   r"\b(?:suicide|suicidal)\s+attempts?\b|\battempt(?:ed)?\s+suicide\b")

    def cssrs_class(text):
        try:
            posts = ast.literal_eval(text)
        except (ValueError, SyntaxError):
            posts = [text]
        sents = [s for p in posts for s in cs.sentences(str(p))]
        r = cs.rule_suicide(sents, {})
        items = [e['item'] for e in r['evidence']]
        if cs.find(sents, attempt, first_person=True):
            return 'Attempt'
        if cs.find(sents, cs.SUICIDE_BEHAVIOUR, first_person=True) or any('plan' in i.lower() for i in items):
            return 'Behavior'
        if r['cssrs_level']:
            return 'Ideation'
        if r['tier'] in ('Mild', 'Moderate'):
            return 'Indicator'
        return 'Supportive'
    labels = ['Supportive', 'Indicator', 'Ideation', 'Behavior', 'Attempt']
    pred = [cssrs_class(t) for t in g.Post]
    y = [labels.index(v) for v in g.Label]
    p = [labels.index(v) for v in pred]
    out['cssrs_rules'] = report(np.array(y), np.array(p), labels)
    suicidal_true = g.Label.isin(['Ideation', 'Behavior', 'Attempt']).values
    suicidal_pred = pd.Series(pred).isin(['Ideation', 'Behavior', 'Attempt']).values
    tp = int((suicidal_true & suicidal_pred).sum())
    out['cssrs_rules']['flag_suicidal_users'] = {'recall': round(tp / suicidal_true.sum(), 4), 'precision': round(tp / max(suicidal_pred.sum(), 1), 4)}
    print(f"[4] C-SSRS rules: 5-class accuracy {out['cssrs_rules']['accuracy']}, macro-F1 {out['cssrs_rules']['macro_f1']}; "
          f"flagging suicidal users recall {out['cssrs_rules']['flag_suicidal_users']['recall']}, "
          f"precision {out['cssrs_rules']['flag_suicidal_users']['precision']}")

    out['minutes'] = round((time.time() - started) / 60, 1)
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('saved', OUT_JSON)


if __name__ == '__main__':
    main()
