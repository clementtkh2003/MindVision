"""
Shortcut check: does the type prediction depend on writing style instead of content? It should not.

Every test-split type post is scored as stored and in two restyled versions:
  contractions  common contractions put back ("I am" -> "I'm", "cannot" -> "can't")
  punctuation   all punctuation removed (". , ! ? ' ..." -> space)
Recall per type is compared. The Depression and Suicidal risk posts (Sarkar, 2024) were published with
contractions expanded and with far fewer full stops than every other source, so a model can learn
"no apostrophe / few full stops = depression" from the training data alone.

  webapp/venv/Scripts/python.exe -I webapp/backend/style_probe.py <model_dir> [--cleaning=run1|run2] [--test=<csv>]

--cleaning scores a model with the cleaning it was trained with: run1 = no contraction expansion,
run2 = contractions expanded but punctuation kept. --test uses another test split, e.g. the second run's
(punctuation kept); the current split has no punctuation left to remove. Only "predictions changed" is
meaningful then, because split membership differs between data builds.
Results go to <model_dir>/style_probe.json.
"""
import json
import os
import re
import sys

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')
sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import pandas as pd

import text_cleaning
from profiling_data import OUT as DATA_DIR, TYPE_LABELS
from risk_analyzer import RiskAnalyzer

CONTRACT = [(r'\bI am\b', "I'm"), (r'\bI have\b', "I've"), (r'\bdo not\b', "don't"), (r'\bdoes not\b', "doesn't"),
            (r'\bdid not\b', "didn't"), (r'\bis not\b', "isn't"), (r'\bwas not\b', "wasn't"), (r'\bcannot\b', "can't"),
            (r'\bit is\b', "it's"), (r'\bthat is\b', "that's"), (r'\bwould not\b', "wouldn't"),
            (r'\bcould not\b', "couldn't"), (r'\bwill not\b', "won't"), (r'\bthey are\b', "they're"),
            (r'\byou are\b', "you're"), (r'\bI would\b', "I'd"), (r'\bI will\b', "I'll")]
_PUNCT_RE = re.compile(r'[^\w\s]')


def contract(text):
    for pattern, repl in CONTRACT:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)
    return text


def no_punctuation(text):
    return re.sub(r'\s+', ' ', _PUNCT_RE.sub(' ', text)).strip()


def predict(analyzer, texts, batch=32):
    out = []
    for i in range(0, len(texts), batch):
        enc = analyzer.tokenizer([text_cleaning.clean_text(t) for t in texts[i:i + batch]], truncation=True,
                                 padding=True, max_length=analyzer.max_len, return_tensors='tf')
        hidden = analyzer.model(enc['input_ids'], attention_mask=enc['attention_mask'], training=False).last_hidden_state[:, 0, :].numpy()
        h = np.maximum(hidden @ analyzer.heads['pre_W'] + analyzer.heads['pre_b'], 0)
        out.extend((h @ analyzer.heads['type_W'] + analyzer.heads['type_b']).argmax(axis=1))
    return np.array(out)


def use_cleaning(name):
    """Score an earlier model with the cleaning it was trained with."""
    if name == 'run1':
        text_cleaning.expand_contractions = lambda t: t
        text_cleaning._fix_mojibake = lambda t: t
    if name in ('run1', 'run2'):
        text_cleaning.remove_punctuation = lambda t: t


def main():
    model_dir = sys.argv[1]
    cleaning = next((a.split('=', 1)[1] for a in sys.argv[2:] if a.startswith('--cleaning=')), 'current')
    test_csv = next((a.split('=', 1)[1] for a in sys.argv[2:] if a.startswith('--test=')), os.path.join(DATA_DIR, 'test.csv'))
    use_cleaning(cleaning)
    analyzer = RiskAnalyzer(model_dir)
    test = pd.read_csv(test_csv)
    test = test[test.type.notna() & (test.type >= 0)]
    y = test.type.astype(int).to_numpy()
    texts = test.text.astype(str).tolist()
    as_stored = predict(analyzer, texts)
    res = {'model_dir': os.path.basename(os.path.normpath(model_dir)), 'cleaning': cleaning,
           'test_split': 'current' if test_csv == os.path.join(DATA_DIR, 'test.csv') else 'other', 'n': int(len(y)),
           'accuracy_as_stored': round(float((as_stored == y).mean()), 4), 'checks': {}}
    for check, fn in (('contractions', contract), ('punctuation', no_punctuation)):
        changed = [fn(t) for t in texts]
        pred = predict(analyzer, changed)
        r = {'posts_changed': int(sum(a != b for a, b in zip(texts, changed))),
             'accuracy': round(float((pred == y).mean()), 4),
             'prediction_changed': round(float((as_stored != pred).mean()), 4), 'recall': {}}
        for k, name in enumerate(TYPE_LABELS):
            m = y == k
            r['recall'][name] = {'as_stored': round(float((as_stored[m] == k).mean()), 4),
                                 'restyled': round(float((pred[m] == k).mean()), 4), 'n': int(m.sum())}
        res['checks'][check] = r
        print(f"[{check}] accuracy {res['accuracy_as_stored']} -> {r['accuracy']}, predictions changed {r['prediction_changed']}")
        for name, rr in r['recall'].items():
            print(f"  {name:22s} as stored {rr['as_stored']:.3f}  restyled {rr['restyled']:.3f}")
    with open(os.path.join(model_dir, 'style_probe.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=2)


if __name__ == '__main__':
    main()
