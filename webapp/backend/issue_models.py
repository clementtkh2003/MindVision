"""
Runs a text through the eight run 7 issue models (one DistilBERT model per mental health issue).

Each model gives the probability that the text shows its issue. The eight probabilities are independent (they do not
add up to 1), so several issues can be high at once. As in run 6, the text is split into overlapping windows of the
model's length; an issue's probability is the mean over the windows, and the depression severity comes from the window
with the highest expected severity.

  from issue_models import IssueModels
  m = IssueModels()                      # webapp/backend/models/mindvision_issue_models_v3/<issue>/
  probs, severity, windows = m.predict(clean_text(journal))
  P, S, seconds = m.predict_many(list_of_cleaned_texts)     # batched, for evaluation
"""
import json
import os
import time

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')

import numpy as np

from profiling_data_v3 import ISSUES, SEVERITY_LABELS, SLUG

MODELS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models', 'mindvision_issue_models_v3')
WINDOW_OVERLAP = 32     # same as risk_analyzer._WINDOW_OVERLAP
MAX_WINDOWS = 40        # same cap as risk_analyzer._MAX_CHUNKS


def _softmax(x):
    e = np.exp(x - x.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)


class IssueModels:
    def __init__(self, models_dir=MODELS_DIR, issues=ISSUES):
        from transformers import AutoTokenizer, TFDistilBertModel
        self.models_dir = models_dir
        self.issues = list(issues)
        self.encoders, self.heads, self.meta = {}, {}, {}
        for issue in self.issues:
            folder = os.path.join(models_dir, SLUG[issue])
            with open(os.path.join(folder, 'labels.json'), encoding='utf-8') as f:
                meta = json.load(f)
            if meta.get('status') != 'done':
                raise RuntimeError(f'{issue}: model in {folder} is not finished')
            self.meta[issue] = meta
            with np.load(os.path.join(folder, 'heads.npz')) as z:
                self.heads[issue] = {k: z[k] for k in z.files}
            self.encoders[issue] = TFDistilBertModel.from_pretrained(os.path.join(folder, 'encoder'))
        self.tokenizer = AutoTokenizer.from_pretrained(os.path.join(models_dir, SLUG[self.issues[0]]))
        self.max_len = min(int(m.get('max_len') or 128) for m in self.meta.values())
        self.version = self.meta[self.issues[0]].get('version', '3.0')

    def _windows(self, text):
        ids = self.tokenizer(text, add_special_tokens=False, truncation=False)['input_ids'] or []
        size = self.max_len - 2
        stride = size - WINDOW_OVERLAP
        out, start = [], 0
        while True:
            out.append(self.tokenizer.build_inputs_with_special_tokens(ids[start:start + size]))
            if start + size >= len(ids) or len(out) >= MAX_WINDOWS:
                return out
            start += stride

    def _run(self, issue, windows, batch=64):
        """Presence probability (and severity probabilities, depression only) of each window."""
        h = self.heads[issue]
        pres, sev = [], []
        for i in range(0, len(windows), batch):
            enc = self.tokenizer.pad({'input_ids': windows[i:i + batch]}, padding=True, return_tensors='tf')
            cls = self.encoders[issue](input_ids=enc['input_ids'], attention_mask=enc['attention_mask'],
                                       training=False).last_hidden_state[:, 0].numpy()
            z = np.maximum(cls @ h['pre_W'] + h['pre_b'], 0.0)
            pres.append(_softmax(z @ h['presence_W'] + h['presence_b'])[:, 1])
            if 'severity_W' in h:
                sev.append(_softmax(z @ h['severity_W'] + h['severity_b']))
        return np.concatenate(pres), (np.concatenate(sev) if sev else None)

    def predict(self, text):
        """({issue: probability}, {severity level: probability} or None, number of windows) for one cleaned text."""
        windows = self._windows(text)
        probs, severity = {}, None
        for issue in self.issues:
            p, s = self._run(issue, windows)
            probs[issue] = float(p.mean())
            if s is not None:
                best = s[int(np.argmax(s @ np.arange(s.shape[1])))]
                severity = {lab: float(best[i]) for i, lab in enumerate(SEVERITY_LABELS)}
        return probs, severity, len(windows)

    def predict_many(self, texts, batch=64, log_every=0):
        """P [n, issues], S [n, 4] (depression severity, NaN without that model), seconds per text (batched)."""
        t0 = time.time()
        owner, windows = [], []
        for n, t in enumerate(texts):
            w = self._windows(t)
            windows.extend(w)
            owner.extend([n] * len(w))
        owner = np.array(owner)
        order = np.argsort([len(w) for w in windows], kind='stable')     # similar lengths together: less padding
        sorted_windows = [windows[i] for i in order]
        P = np.zeros((len(texts), len(self.issues)))
        S = np.full((len(texts), len(SEVERITY_LABELS)), np.nan)
        counts = np.bincount(owner, minlength=len(texts))
        for j, issue in enumerate(self.issues):
            p_sorted, s_sorted = self._run(issue, sorted_windows, batch)
            p = np.empty_like(p_sorted)
            p[order] = p_sorted
            P[:, j] = np.bincount(owner, weights=p, minlength=len(texts)) / counts
            if s_sorted is not None:
                s = np.empty_like(s_sorted)
                s[order] = s_sorted
                expected = s @ np.arange(s.shape[1])
                best = {}
                for w, (o, e) in enumerate(zip(owner, expected)):
                    if o not in best or e > expected[best[o]]:
                        best[o] = w
                for o, w in best.items():
                    S[o] = s[w]
            if log_every:
                print(f'  {issue}: done ({time.time() - t0:.0f} s)', flush=True)
        return P, S, (time.time() - t0) / max(len(texts), 1)
