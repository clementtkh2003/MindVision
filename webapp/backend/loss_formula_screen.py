"""
Quick screen of training loss formulas for the type and severity outputs (18 Dec 2026), before a full training run.

Full fine-tuning takes about 3 hours per run on this CPU, so the formulas are first compared on cached features:
each saved encoder reads every post once, and only the small output layers (768 -> 768 ReLU -> K, as in
train_profiling_model.Profiler) are trained with each formula. The encoders stay frozen, so this shows how a formula
moves the decision boundary on fixed features, not how it would reshape the encoder in a full run; it is a screen
for choosing what to train, not a result.

  features  type: run 13's encoder (256 tokens) on dataset/processed_types_v3 train + val (first 256 tokens)
            severity: run 6's encoder (128 tokens) on the severity rows of dataset/processed_profiler_v2_sev
            -> models/loss_formula_study/features_{type,severity}.npz
  screen    trains the output layers with each formula, 3 seeds, two readings:
              A  layers trained on the training posts' features, scored on validation. The encoders saw these
                 training posts, so their features are easier than new posts' (the layers can overfit them).
              B  2-fold cross-validation inside the validation posts (features the encoder never trained on).
            -> models/loss_formula_study/screen_{type,severity}.json
The test split is not read.

Formulas (z = logits, p = softmax(z), y = true class, K classes, n_k = training posts of class k, pi_k = n_k / n):
  ce_weighted   sum_i w_y * -log p_y / sum_i w_y, w_k = n / (K n_k) clipped to [0.2, 5]     (runs 1-13)
  ce            -log p_y
  label_smooth  -sum_k q_k log p_k, q = (1 - eps) onehot(y) + eps / K, eps = 0.1            (Szegedy et al., 2016)
  focal         -alpha_y (1 - p_y)^gamma log p_y, gamma = 2, alpha = w                       (Lin et al., 2017)
  class_bal     w_k = (1 - beta) / (1 - beta^n_k), beta = 0.999, normalised to mean 1, on CE (Cui et al., 2019)
  logit_adjust  -log softmax(z + tau log pi)_y, tau = 1; predict with z alone               (Menon et al., 2021)
  ldam          -log softmax(s (z' - Delta_y onehot(y)))_y, Delta_k = C / n_k^(1/4), max 0.5; s = 30 on
                normalised features and weights; class weights deferred to the second half (DRW) (Cao et al., 2019)
  poly1         CE + eps (1 - p_y), eps = 1                                                 (Leng et al., 2022)
Severity only (ordered levels Minimal < Mild < Moderate < Severe):
  coral         K-1 binary outputs sharing one weight vector, P(level > k) = sigmoid(g(x) + b_k);
                level = number of P > 0.5                                                   (Cao, Mirjalili & Raschka, 2020)
  corn          K-1 conditional binary outputs, P(level > k | level > k-1), trained on the rows that passed
                k-1; P(level > k) = product                                                   (Shi, Cao & Raschka, 2023)
  emd2          squared Earth Mover's Distance: sum_k (CDF_p(k) - CDF_y(k))^2               (Hou, Yu & Samaras, 2016)
  ce_emd2       weighted CE + emd2
  sord          soft ordinal labels q_k = softmax(-(k - y)^2), cross-entropy against q     (Diaz & Marathe, 2019)
Severity, second screen (18 Dec 2026, after run 14):
  oll1          ordinal log loss -sum_k log(1 - p_k) |k - y|, alpha = 1                     (Castagnos et al., 2022)
  cdw2          class-distance-weighted CE, the same form with |k - y|^2                   (Polat et al., 2025)
  ce_oll1       weighted CE + oll1
  binomial      unimodal output: one logit, s = sigmoid(z), p_k = C(K-1, k) s^k (1-s)^(K-1-k), CE on p
                                                                                            (Beckham & Pal, 2017)
  mse_reg       regression: one output, (z - y)^2, level = z rounded and clipped to 0..K-1
  ce_median     weighted CE, but the level read is the median of p (the decision that minimises the expected
                distance |k - y|) instead of the argmax
  mixup         weighted CE on mixed features and labels, x = l x_i + (1-l) x_j, l ~ Beta(0.2, 0.2) (Zhang et al., 2018)

Run:
  webapp/venv/Scripts/python.exe -I webapp/backend/loss_formula_screen.py features
  webapp/venv/Scripts/python.exe -I webapp/backend/loss_formula_screen.py screen
"""
import json
import math
import os
import sys
import time

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
MODELS = os.path.join(HERE, 'models')
OUT = os.path.join(MODELS, 'loss_formula_study')
SETS = {
    'type': {'model': os.path.join(MODELS, 'mindvision_profiler_v3_run13_types256'),
             'data': os.path.join(ROOT, 'dataset', 'processed_types_v3'), 'column': 'type'},
    'severity': {'model': os.path.join(MODELS, 'mindvision_profiler_v2_run6_sev'),
                 'data': os.path.join(ROOT, 'dataset', 'processed_profiler_v2_sev'), 'column': 'severity'},
}
SEVERITY_LABELS = ['Minimal', 'Mild', 'Moderate', 'Severe']


def features():
    import tensorflow as tf
    from transformers import AutoTokenizer, TFDistilBertModel
    os.makedirs(OUT, exist_ok=True)
    for name, s in SETS.items():
        path = os.path.join(OUT, f'features_{name}.npz')
        if os.path.exists(path):
            print(f'{name}: {path} exists, kept')
            continue
        meta = json.load(open(os.path.join(s['model'], 'labels.json'), encoding='utf-8'))
        max_len = meta.get('max_len', 128)
        tok = AutoTokenizer.from_pretrained(s['model'])
        enc_model = TFDistilBertModel.from_pretrained(os.path.join(s['model'], 'encoder'))
        out = {}
        for split in ('train', 'val'):
            df = pd.read_csv(os.path.join(s['data'], f'{split}.csv'))
            df = df[df[s['column']] >= 0].reset_index(drop=True)
            feats, t0 = [], time.time()
            for i in range(0, len(df), 64):
                enc = tok(list(df.text.astype(str)[i:i + 64]), truncation=True, padding='max_length',
                          max_length=max_len, return_tensors='np')
                h = enc_model(input_ids=enc['input_ids'], attention_mask=enc['attention_mask'],
                              training=False).last_hidden_state[:, 0]
                feats.append(h.numpy().astype('float32'))
                if (i // 64) % 40 == 0:
                    print(f'{name} {split}: {i + len(feats[-1])}/{len(df)} ({time.time() - t0:.0f} s)', flush=True)
            out[f'{split}_x'] = np.concatenate(feats)
            out[f'{split}_y'] = df[s['column']].values.astype('int64')
        labels = meta['type_labels'] if name == 'type' else SEVERITY_LABELS
        np.savez(path, labels=np.array(labels), max_len=max_len, **out)
        print(f'{name}: saved {path}', flush=True)


# ---------------------------------------------------------------- the formulas (TensorFlow, on the output layers)

def make_loss(name, counts, K):
    import tensorflow as tf
    n = counts.sum()
    prior = counts / n
    w = np.clip(n / (K * np.maximum(counts, 1)), 0.2, 5.0).astype('float32')
    beta = 0.999
    cb = (1 - beta) / (1 - beta ** np.maximum(counts, 1))
    cb = (cb / cb.mean()).astype('float32')
    log_prior = tf.constant(np.log(np.maximum(prior, 1e-8)).astype('float32'))
    W, CB = tf.constant(w), tf.constant(cb)
    margins = 1.0 / np.maximum(counts, 1) ** 0.25
    margins = tf.constant((margins * 0.5 / margins.max()).astype('float32'))

    def onehot(y):
        return tf.one_hot(y, K)

    def ce_w(y, z, weights):
        ce = tf.nn.sparse_softmax_cross_entropy_with_logits(labels=y, logits=z)
        wy = tf.gather(weights, y)
        return tf.reduce_sum(ce * wy) / tf.reduce_sum(wy)

    def cdf(p):
        return tf.cumsum(p, axis=1)

    ordinal = np.arange(K, dtype='float32')
    log_comb = tf.constant(np.log([math.comb(K - 1, k) for k in range(K)]).astype('float32'))

    def binomial_logp(z):
        ls, l1s = tf.math.log_sigmoid(z[:, :1]), tf.math.log_sigmoid(-z[:, :1])
        return log_comb[None, :] + ordinal[None, :] * ls + (K - 1 - ordinal[None, :]) * l1s

    def loss(y, z, progress):
        y = tf.cast(y, tf.int32)
        if name in ('ce_weighted', 'ce_median'):
            return ce_w(y, z, W)
        if name in ('oll1', 'cdw2', 'ce_oll1'):
            dist = tf.abs(ordinal[None, :] - tf.cast(y, tf.float32)[:, None]) ** (2.0 if name == 'cdw2' else 1.0)
            oll = tf.reduce_mean(-tf.reduce_sum(tf.math.log(tf.maximum(1 - tf.nn.softmax(z), 1e-7)) * dist, 1))
            return oll + (ce_w(y, z, W) if name == 'ce_oll1' else 0.0)
        if name == 'binomial':
            return tf.reduce_mean(-tf.reduce_sum(onehot(y) * binomial_logp(z), 1))
        if name == 'mse_reg':
            return tf.reduce_mean((z[:, 0] - tf.cast(y, tf.float32)) ** 2)
        if name == 'mixup':
            return ce_w(y, z, W)
        if name == 'ce':
            return tf.reduce_mean(tf.nn.sparse_softmax_cross_entropy_with_logits(labels=y, logits=z))
        if name == 'label_smooth':
            q = onehot(y) * 0.9 + 0.1 / K
            return tf.reduce_mean(tf.nn.softmax_cross_entropy_with_logits(labels=q, logits=z))
        if name == 'focal':
            logp = tf.nn.log_softmax(z)
            lp = tf.reduce_sum(onehot(y) * logp, 1)
            wy = tf.gather(W, y)
            return tf.reduce_sum(-wy * (1 - tf.exp(lp)) ** 2 * lp) / tf.reduce_sum(wy)
        if name == 'class_bal':
            return ce_w(y, z, CB)
        if name == 'logit_adjust':
            return tf.reduce_mean(tf.nn.sparse_softmax_cross_entropy_with_logits(labels=y, logits=z + log_prior))
        if name == 'ldam':   # z is already the cosine logit here (see Head); margin on the true class, scale 30
            zz = 30.0 * (z - onehot(y) * tf.gather(margins, y)[:, None])
            weights = W if progress >= 0.5 else tf.ones(K)   # deferred re-weighting
            return ce_w(y, zz, weights)
        if name == 'poly1':
            ce = tf.nn.sparse_softmax_cross_entropy_with_logits(labels=y, logits=z)
            pt = tf.reduce_sum(onehot(y) * tf.nn.softmax(z), 1)
            return tf.reduce_mean(ce + (1 - pt))
        if name == 'emd2':
            return tf.reduce_mean(tf.reduce_sum((cdf(tf.nn.softmax(z)) - cdf(onehot(y))) ** 2, 1))
        if name == 'ce_emd2':
            return ce_w(y, z, W) + tf.reduce_mean(tf.reduce_sum((cdf(tf.nn.softmax(z)) - cdf(onehot(y))) ** 2, 1))
        if name == 'sord':
            d = (ordinal[None, :] - tf.cast(y, tf.float32)[:, None]) ** 2
            q = tf.nn.softmax(-d)
            return tf.reduce_mean(tf.nn.softmax_cross_entropy_with_logits(labels=q, logits=z))
        if name == 'coral':   # z: K-1 logits, P(level > k)
            t = tf.cast(tf.range(K - 1)[None, :] < y[:, None], tf.float32)
            return tf.reduce_mean(tf.reduce_sum(tf.nn.sigmoid_cross_entropy_with_logits(labels=t, logits=z), 1))
        if name == 'corn':    # task k uses rows with level >= k (they passed k-1), target level > k
            yk = y[:, None]
            k = tf.range(K - 1)[None, :]
            use = tf.cast(yk >= k, tf.float32)
            t = tf.cast(yk > k, tf.float32)
            bce = tf.nn.sigmoid_cross_entropy_with_logits(labels=t, logits=z)
            return tf.reduce_sum(bce * use) / tf.reduce_sum(use)
        raise ValueError(name)
    return loss


def predict_classes(name, z):
    """Class from the output: argmax for softmax formulas; for CORAL/CORN the number of P(level > k) above 0.5."""
    if name == 'coral':
        return (1 / (1 + np.exp(-z)) > 0.5).sum(1)
    if name == 'corn':
        p = np.cumprod(1 / (1 + np.exp(-z)), axis=1)
        return (p > 0.5).sum(1)
    if name == 'mse_reg':
        return np.clip(np.rint(z[:, 0]), 0, 3).astype(int)
    if name == 'binomial':
        return np.clip(np.floor(1 / (1 + np.exp(-z[:, 0])) * 4), 0, 3).astype(int)   # mode of Binomial(3, s) = floor(4s)
    if name == 'ce_median':
        p = np.exp(z - z.max(1, keepdims=True)); p /= p.sum(1, keepdims=True)
        return (np.cumsum(p, 1)[:, :-1] < 0.5).sum(1)
    return z.argmax(1)


def train_head(name, x, y, K, seed, epochs=8, batch=64, lr=1e-3):
    import tensorflow as tf
    tf.keras.utils.set_random_seed(seed)
    outputs = K - 1 if name in ('coral', 'corn') else 1 if name in ('binomial', 'mse_reg') else K
    counts = np.bincount(y, minlength=K).astype('float64')
    loss_fn = make_loss(name, counts, K)
    pre = tf.keras.layers.Dense(768, activation='relu')
    drop = tf.keras.layers.Dropout(0.2)
    if name == 'coral':   # one shared weight vector, K-1 biases (rank consistency)
        shared = tf.keras.layers.Dense(1, use_bias=False)
        bias = tf.Variable(np.linspace(1, -1, K - 1).astype('float32'))
        head = lambda h: shared(h) + bias[None, :]
        extra = [bias]
    elif name == 'ldam':  # cosine logits: normalised features and class weights
        Wc = tf.Variable(tf.random.normal((768, K), stddev=0.05, seed=seed))
        head = lambda h: tf.matmul(tf.math.l2_normalize(h, 1), tf.math.l2_normalize(Wc, 0))
        extra = [Wc]
    else:
        dense = tf.keras.layers.Dense(outputs)
        head = dense
        extra = []
    _ = head(pre(tf.zeros((1, 768))))   # build the layers
    variables = pre.trainable_variables + ([*shared.trainable_variables] if name == 'coral' else
                                           [] if name == 'ldam' else dense.trainable_variables) + extra
    opt = tf.keras.optimizers.Adam(lr)
    rng = np.random.RandomState(seed)
    steps = epochs * int(np.ceil(len(x) / batch))
    step = 0
    for _ in range(epochs):
        order = rng.permutation(len(x))
        for i in range(0, len(x), batch):
            idx = order[i:i + batch]
            with tf.GradientTape() as tape:
                if name == 'mixup':
                    lam = float(rng.beta(0.2, 0.2))
                    j = rng.permutation(len(idx))
                    xm = lam * x[idx] + (1 - lam) * x[idx][j]
                    z = head(drop(pre(tf.constant(xm)), training=True))
                    loss = lam * loss_fn(tf.constant(y[idx]), z, step / steps) \
                        + (1 - lam) * loss_fn(tf.constant(y[idx][j]), z, step / steps)
                else:
                    z = head(drop(pre(tf.constant(x[idx])), training=True))
                    loss = loss_fn(tf.constant(y[idx]), z, step / steps)
            opt.apply_gradients(zip(tape.gradient(loss, variables), variables))
            step += 1
    return lambda xs: np.asarray(head(pre(tf.constant(xs))))


def scores(y, pred, K):
    from sklearn.metrics import accuracy_score, f1_score, mean_absolute_error
    out = {'accuracy': float(accuracy_score(y, pred)),
           'macro_f1': float(f1_score(y, pred, average='macro', labels=list(range(K)), zero_division=0))}
    if K == 4:
        out['within_one_level'] = float(np.mean(np.abs(y - pred) <= 1))
        out['mae_levels'] = float(mean_absolute_error(y, pred))
    return out


def screen():
    os.makedirs(OUT, exist_ok=True)
    plans = {
        'type': ['ce_weighted', 'ce', 'label_smooth', 'focal', 'class_bal', 'logit_adjust', 'ldam', 'poly1'],
        'severity': ['ce_weighted', 'ce', 'label_smooth', 'focal', 'class_bal', 'logit_adjust', 'ldam', 'poly1',
                     'coral', 'corn', 'emd2', 'ce_emd2', 'sord'],
        'severity2': ['ce_weighted', 'oll1', 'cdw2', 'ce_oll1', 'binomial', 'mse_reg', 'ce_median', 'mixup'],
    }
    only = sys.argv[2:]
    for name, formulas in plans.items():
        if only and name not in only:
            continue
        z = np.load(os.path.join(OUT, f'features_{"severity" if name == "severity2" else name}.npz'))
        K = len(z['labels'])
        xtr, ytr, xva, yva = z['train_x'], z['train_y'], z['val_x'], z['val_y']
        folds = np.random.RandomState(0).permutation(len(xva)) % 2
        result = {'labels': z['labels'].tolist(), 'rows': {'train': len(xtr), 'val': len(xva)},
                  'val_class_counts': np.bincount(yva, minlength=K).tolist(),
                  'majority_class_val_accuracy': float(np.bincount(yva).max() / len(yva)), 'formulas': {}}
        for f in formulas:
            t0 = time.time()
            a_runs, b_runs = [], []
            for seed in (1, 2, 3):
                model = train_head(f, xtr, ytr, K, seed)
                a_runs.append(scores(yva, predict_classes(f, model(xva)), K))
                pred = np.empty_like(yva)
                for k in (0, 1):
                    m = train_head(f, xva[folds != k], yva[folds != k], K, seed, epochs=20)
                    pred[folds == k] = predict_classes(f, m(xva[folds == k]))
                b_runs.append(scores(yva, pred, K))
            mean = lambda runs: {k: round(float(np.mean([r[k] for r in runs])), 4) for k in runs[0]}
            sd = lambda runs: {k: round(float(np.std([r[k] for r in runs])), 4) for k in runs[0]}
            result['formulas'][f] = {'A_train_to_val': mean(a_runs), 'A_sd': sd(a_runs),
                                     'B_val_2fold': mean(b_runs), 'B_sd': sd(b_runs)}
            print(f"{name:8s} {f:13s} A acc {result['formulas'][f]['A_train_to_val']['accuracy']:.4f} "
                  f"F1 {result['formulas'][f]['A_train_to_val']['macro_f1']:.4f} | "
                  f"B acc {result['formulas'][f]['B_val_2fold']['accuracy']:.4f} "
                  f"F1 {result['formulas'][f]['B_val_2fold']['macro_f1']:.4f}  ({time.time() - t0:.0f} s)", flush=True)
        with open(os.path.join(OUT, f'screen_{name}.json'), 'w', encoding='utf-8') as fh:
            json.dump(result, fh, indent=2)


if __name__ == '__main__':
    {'features': features, 'screen': screen}[sys.argv[1]]()
