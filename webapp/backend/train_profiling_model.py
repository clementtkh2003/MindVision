"""
Trains the MindVision profiling model (v2): one DistilBERT encoder with two outputs.

  type head      one probability per type: Normal + 12 mental health types (profiling_data.TYPE_LABELS),
                 or the type_labels in the --data folder's summary.json (run 8: Normal + 8 issues)
  severity head  Minimal / Mild / Moderate / Severe, learned from expert-annotated depression
                 severity data (DepSeverity, DepSign)

Each training row has a label for one head only; the other head's loss is masked out.
Class weights balance the classes. The epoch with the best validation macro-F1 (type + severity)
is kept and then scored once on the held-out test split.

Run (about 3 hours on a 14-core CPU):
  webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py
Candidate model (kept apart from the deployed one, not scored on the test split; compare_candidate.py decides):
  webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --max-len 256 --out <dir> --skip-test
Progress is saved every --ckpt-every steps in <out>/checkpoint; the same command with --resume continues from there.
Run 9 (class weights that keep their effect, otherwise run 6's recipe and data):
  webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --data dataset/processed_profiler_v2_sev --loss-norm rows --out webapp/backend/models/mindvision_profiler_v2_run9_lossnorm --skip-test
Run 11 (a severity-only model: only the rows with a severity label, epochs chosen by severity macro-F1 alone,
class weights given so each level gets the share of the training signal it had in run 6; see compare_run11_candidate.py):
  webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --data dataset/processed_profiler_v2_sev --heads severity --severity-weights <4 weights> --out webapp/backend/models/mindvision_profiler_v2_run11_sevonly --skip-test
Run 12 (a type-only model: only the rows with a type label, epochs chosen by type macro-F1 alone, run 6's type weights;
see compare_run12_candidate.py):
  webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --data dataset/processed_profiler_v2_sev --heads type --out webapp/backend/models/mindvision_profiler_v2_run12_typeonly --skip-test
Run 13 (types only, Normal + 8 issues, 256 tokens; data without any severity column, build_type_data.py; see
compare_run13_candidate.py). A type-only model is saved without a severity output (no severity_W/b in heads.npz,
severity_labels empty in labels.json):
  webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --data dataset/processed_types_v3 --heads type --max-len 256 --out webapp/backend/models/mindvision_profiler_v3_run13_types256 --skip-test
Loss formulas (18 Dec 2026; the defaults, --type-loss ce and --severity-loss ce, train exactly as runs 1-13):
  --type-loss rdrop     R-Drop (Liang et al., 2021): each batch goes through the model twice with different dropout
                        masks; loss = mean of the two weighted cross-entropies + alpha * symmetric KL divergence
                        between the two type distributions, alpha = --rdrop-alpha (default 1.0). Twice the compute.
  --severity-loss corn  CORN ordinal loss (Shi, Cao & Raschka, 2023): the severity output has K-1 = 3 logits,
                        P(level > k | level > k-1) = sigmoid(z_k), trained by binary cross-entropy on the rows that
                        passed k-1; P(level > k) is the running product. Saved severity probabilities are the level
                        distribution P(level = k); the level read from it is its median (the CORN paper's rule:
                        count of P(level > k) > 0.5), not its argmax.
  Run 14 (CORN severity, otherwise run 6's recipe and data; see compare_run14_candidate.py):
    webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --data dataset/processed_profiler_v2_sev --severity-loss corn --out webapp/backend/models/mindvision_profiler_v2_run14_corn --skip-test
  Run 15 (R-Drop types, otherwise run 13's recipe and data; see compare_run15_candidate.py):
    webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --data dataset/processed_types_v3 --heads type --max-len 256 --type-loss rdrop --out webapp/backend/models/mindvision_profiler_v3_run15_rdrop --skip-test
  Why these two: loss_formula_screen.py compared 8 type and 13 severity formulas on frozen encoder features
  (models/loss_formula_study/); no output-layer formula changed type accuracy by more than about a point, and CORN
  gave the highest severity accuracy there. R-Drop acts through the encoder's dropout, so only full training can test it.
Smoke test:
  webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --limit 300 --epochs 1 --out <tmp dir>
"""
import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')

import numpy as np
import pandas as pd
import tensorflow as tf
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from transformers import AutoTokenizer, TFDistilBertModel
from transformers.modeling_tf_utils import keras

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from profiling_data import OUT as DATA_DIR, SEVERITY_LABELS, TYPE_LABELS  # noqa: E402

BASE_MODEL = 'distilbert-base-uncased'
DEFAULT_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models', 'mindvision_profiler_v2')
SEED = 42


class Profiler(keras.Model):
    def __init__(self, encoder, n_types, n_severity):
        """n_severity is the number of severity outputs: 4 levels, or 3 (K-1) for the CORN loss."""
        super().__init__()
        self.encoder = encoder
        self.drop_in = keras.layers.Dropout(0.1)
        self.pre = keras.layers.Dense(768, activation='relu', name='pre_classifier')
        self.drop_out = keras.layers.Dropout(0.2)
        self.type_head = keras.layers.Dense(n_types, name='type_head')
        self.severity_head = keras.layers.Dense(n_severity, name='severity_head')

    def call(self, inputs, training=False):
        hidden = self.encoder(input_ids=inputs['input_ids'], attention_mask=inputs['attention_mask'],
                              training=training).last_hidden_state[:, 0]
        hidden = self.drop_out(self.pre(self.drop_in(hidden, training=training)), training=training)
        return self.type_head(hidden), self.severity_head(hidden)


def class_weights(labels, n, cap=5.0):
    labels = labels[labels >= 0]
    counts = np.bincount(labels, minlength=n).astype('float32')
    w = len(labels) / (n * np.maximum(counts, 1))
    return np.clip(w, 0.2, cap).astype('float32')


def masked_loss(labels, logits, weights, norm='weights'):
    """Class-weighted cross-entropy over the rows labelled for this head.
    norm='weights' (runs 1-8) divides by the batch's sum of weights. With about 3.5 severity rows in a batch of 16,
    that cancels most of the class weights: a row alone in its batch gets full weight whatever its class, so over
    run 6's training Mild got 6.9% of the severity signal instead of the intended 15.8%, Severe 19.3% instead of 28.2%.
    norm='rows' (run 9) divides by the number of labelled rows, so each row counts in proportion to its class weight."""
    mask = tf.cast(labels >= 0, tf.float32)
    safe = tf.maximum(labels, 0)
    ce = tf.nn.sparse_softmax_cross_entropy_with_logits(labels=safe, logits=logits)
    w = tf.gather(weights, safe) * mask
    denominator = tf.reduce_sum(mask) if norm == 'rows' else tf.reduce_sum(w)
    return tf.reduce_sum(ce * w) / tf.maximum(denominator, 1e-6)


def corn_loss(labels, logits):
    """CORN (Shi, Cao & Raschka, 2023). logits: (batch, K-1); task k (P(level > k | level > k-1)) is trained on the
    rows whose level is at least k, with target level > k; averaged over all (row, task) pairs used. Rows without a
    severity label (-1) take part in no task."""
    y = labels[:, None]
    k = tf.range(tf.shape(logits)[1], dtype=labels.dtype)[None, :]
    use = tf.cast(y >= k, tf.float32)
    target = tf.cast(y > k, tf.float32)
    bce = tf.nn.sigmoid_cross_entropy_with_logits(labels=target, logits=logits)
    return tf.reduce_sum(bce * use) / tf.maximum(tf.reduce_sum(use), 1e-6)


def corn_probabilities(logits):
    """(batch, K-1) CORN logits -> (batch, K) level distribution: P(level > k) is the running product of the
    conditional sigmoids, P(level = k) = P(level > k-1) - P(level > k)."""
    above = tf.math.cumprod(tf.sigmoid(logits), axis=1)
    ones = tf.ones_like(above[:, :1])
    zeros = tf.zeros_like(above[:, :1])
    return tf.concat([ones, above], 1) - tf.concat([above, zeros], 1)


def severity_levels(prob, rule):
    """Level from the severity distribution: argmax (cross-entropy runs) or median (CORN, = count of P(level > k) > 0.5)."""
    if rule == 'median':
        return (np.cumsum(prob, axis=1)[:, :-1] < 0.5).sum(1)
    return prob.argmax(1)


def symmetric_kl(logits_a, logits_b, mask):
    """R-Drop's term: 0.5 * (KL(p_a || p_b) + KL(p_b || p_a)), averaged over the rows in mask."""
    la, lb = tf.nn.log_softmax(logits_a), tf.nn.log_softmax(logits_b)
    pa, pb = tf.exp(la), tf.exp(lb)
    kl = 0.5 * tf.reduce_sum(pa * (la - lb) + pb * (lb - la), axis=1)
    return tf.reduce_sum(kl * mask) / tf.maximum(tf.reduce_sum(mask), 1e-6)


def encode(tokenizer, texts, max_len):
    enc = tokenizer(list(texts), truncation=True, padding='max_length', max_length=max_len, return_tensors='np')
    return {'input_ids': enc['input_ids'].astype('int32'), 'attention_mask': enc['attention_mask'].astype('int32')}


def predict(model, enc, batch=64, severity_loss='ce'):
    t_out, s_out = [], []
    for i in range(0, len(enc['input_ids']), batch):
        t, s = model({k: v[i:i + batch] for k, v in enc.items()}, training=False)
        t_out.append(tf.nn.softmax(t).numpy())
        s_out.append((corn_probabilities(s) if severity_loss == 'corn' else tf.nn.softmax(s)).numpy())
    return np.concatenate(t_out), np.concatenate(s_out)


def scores(df, t_prob, s_prob, severity_rule='argmax'):
    """Validation/test figures; each head's figures only when the split has rows for it (a one-head model has none for the other)."""
    t_rows, s_rows = df.type.values >= 0, df.severity.values >= 0
    t_true, t_pred = df.type.values[t_rows], t_prob[t_rows].argmax(1)
    s_true, s_pred = df.severity.values[s_rows], severity_levels(s_prob[s_rows], severity_rule)
    out = {}
    if t_rows.any():
        out.update(type_accuracy=float(accuracy_score(t_true, t_pred)),
                   type_macro_f1=float(f1_score(t_true, t_pred, average='macro')))
    if s_rows.any():
        out.update(severity_accuracy=float(accuracy_score(s_true, s_pred)),
                   severity_macro_f1=float(f1_score(s_true, s_pred, average='macro')))
    return out, (t_true, t_pred, s_true, s_pred)


def merit(h):
    """How epochs are compared: type + severity macro-F1, or one of them alone for a one-head model."""
    return h.get('type_macro_f1', 0.0) + h.get('severity_macro_f1', 0.0)


def save(model, tokenizer, out, meta, heads='both'):
    """Encoder, tokenizer, heads.npz and labels.json; a type-only model (heads='type') is saved without its untrained
    severity output (from run 13; run 12 still saved it)."""
    os.makedirs(out, exist_ok=True)
    model.encoder.save_pretrained(os.path.join(out, 'encoder'))
    tokenizer.save_pretrained(out)
    parts = dict(pre_W=model.pre.kernel.numpy(), pre_b=model.pre.bias.numpy(),
                 type_W=model.type_head.kernel.numpy(), type_b=model.type_head.bias.numpy())
    if heads != 'type':
        parts.update(severity_W=model.severity_head.kernel.numpy(), severity_b=model.severity_head.bias.numpy())
    np.savez(os.path.join(out, 'heads.npz'), **parts)
    with open(os.path.join(out, 'labels.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, indent=2)


def data_type_labels(data_dir):
    """The data folder's own type list (summary.json 'type_labels'), else the 13 types of profiling_data."""
    path = os.path.join(data_dir, 'summary.json')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            labels = json.load(f).get('type_labels')
        if labels:
            return list(labels)
    return list(TYPE_LABELS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--epochs', type=int, default=3)
    ap.add_argument('--batch', type=int, default=16)
    ap.add_argument('--max-len', type=int, default=128)
    ap.add_argument('--lr', type=float, default=3e-5)
    ap.add_argument('--loss-norm', choices=('weights', 'rows'), default='weights',
                    help="how each head's weighted loss is averaged (see masked_loss); 'rows' from run 9")
    ap.add_argument('--heads', choices=('both', 'severity', 'type'), default='both',
                    help="'severity' (run 11) or 'type' (run 12) trains on the rows with that label only; the other head is left untrained")
    ap.add_argument('--severity-weights', default='',
                    help='four comma-separated severity class weights (Minimal,Mild,Moderate,Severe) instead of balanced ones')
    ap.add_argument('--type-loss', choices=('ce', 'rdrop'), default='ce',
                    help="type loss: 'ce' weighted cross-entropy (runs 1-13), 'rdrop' adds R-Drop's KL term (run 15)")
    ap.add_argument('--rdrop-alpha', type=float, default=1.0, help='weight of the R-Drop KL term')
    ap.add_argument('--severity-loss', choices=('ce', 'corn'), default='ce',
                    help="severity loss: 'ce' weighted cross-entropy (runs 1-12), 'corn' ordinal CORN (run 14)")
    ap.add_argument('--limit', type=int, default=0, help='use only this many rows per split (smoke test)')
    ap.add_argument('--out', default=DEFAULT_OUT)
    ap.add_argument('--data', default=DATA_DIR, help='folder with train.csv, val.csv and test.csv')
    ap.add_argument('--skip-test', action='store_true', help='do not score the test split (candidate models)')
    ap.add_argument('--ckpt-every', type=int, default=200, help='steps between checkpoints')
    ap.add_argument('--resume', action='store_true', help='continue from the last checkpoint in --out')
    args = ap.parse_args()

    tf.random.set_seed(SEED)
    np.random.seed(SEED)
    os.makedirs(args.out, exist_ok=True)
    log_path = os.path.join(args.out, 'training_log.txt')

    def log(msg):
        line = f'[{datetime.now():%H:%M:%S}] {msg}'
        print(line, flush=True)
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(line + '\n')

    splits = {n: pd.read_csv(os.path.join(args.data, f'{n}.csv')) for n in ('train', 'val', 'test')}
    if any('severity' not in d.columns for d in splits.values()):   # type-only data (build_type_data.py, run 13)
        if args.heads != 'type':
            sys.exit(f'{args.data} has no severity column: train it with --heads type')
        splits = {n: d.assign(severity=-1) for n, d in splits.items()}
    type_labels = data_type_labels(args.data)
    log(f'data: {os.path.abspath(args.data)}; {len(type_labels)} types: {", ".join(type_labels)}')
    if args.heads != 'both':
        column = 'severity' if args.heads == 'severity' else 'type'
        splits = {n: d[d[column] >= 0].reset_index(drop=True) for n, d in splits.items()}
    if args.limit:
        splits = {n: d.head(args.limit) for n, d in splits.items()}
    log(f'rows: ' + ', '.join(f'{n} {len(d)}' for n, d in splits.items()) + f'; epochs {args.epochs}, batch {args.batch}, max_len {args.max_len}, lr {args.lr}, loss_norm {args.loss_norm}'
        + ('' if args.heads == 'both' else f', heads {args.heads}')
        + ('' if args.type_loss == 'ce' else f', type loss {args.type_loss} (alpha {args.rdrop_alpha})')
        + ('' if args.severity_loss == 'ce' else f', severity loss {args.severity_loss}'))
    severity_rule = 'median' if args.severity_loss == 'corn' else 'argmax'

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
    enc = {n: encode(tokenizer, d.text.astype(str), args.max_len) for n, d in splits.items()}
    train = splits['train']
    type_w = tf.constant(class_weights(train.type.values, len(type_labels)))
    if args.severity_weights:
        given = [float(v) for v in args.severity_weights.split(',')]
        if len(given) != len(SEVERITY_LABELS):
            sys.exit(f'--severity-weights needs {len(SEVERITY_LABELS)} values')
        sev_w = tf.constant(np.array(given, dtype='float32'))
    else:
        sev_w = tf.constant(class_weights(train.severity.values, len(SEVERITY_LABELS)))
    log(f'type weights {np.round(type_w.numpy(), 2).tolist()}; severity weights {np.round(sev_w.numpy(), 2).tolist()}')

    y_types, y_sevs = train.type.values.astype('int32'), train.severity.values.astype('int32')
    per_epoch = int(np.ceil(len(train) / args.batch))

    n_sev_out = len(SEVERITY_LABELS) - 1 if args.severity_loss == 'corn' else len(SEVERITY_LABELS)
    model = Profiler(TFDistilBertModel.from_pretrained(BASE_MODEL), len(type_labels), n_sev_out)
    model({k: v[:2] for k, v in enc['train'].items()})  # build the heads
    steps = args.epochs * per_epoch
    optimizer = keras.optimizers.Adam(learning_rate=keras.optimizers.schedules.PolynomialDecay(args.lr, steps, 0.0))

    def severity_loss(y_sev, s_logits):
        if args.severity_loss == 'corn':
            return corn_loss(y_sev, s_logits)
        return masked_loss(y_sev, s_logits, sev_w, args.loss_norm)

    @tf.function
    def train_step(x, y_type, y_sev):
        with tf.GradientTape() as tape:
            if args.type_loss == 'rdrop':
                # the batch twice in one pass: dropout draws different masks for the two copies
                both = {k: tf.concat([v, v], 0) for k, v in x.items()}
                t_all, s_all = model(both, training=True)
                t1, t2 = tf.split(t_all, 2)
                s1, s2 = tf.split(s_all, 2)
                t_mask = tf.cast(y_type >= 0, tf.float32)
                t_loss = 0.5 * (masked_loss(y_type, t1, type_w, args.loss_norm)
                                + masked_loss(y_type, t2, type_w, args.loss_norm)) \
                    + args.rdrop_alpha * symmetric_kl(t1, t2, t_mask)
                s_loss = 0.5 * (severity_loss(y_sev, s1) + severity_loss(y_sev, s2))
            else:
                t_logits, s_logits = model(x, training=True)
                t_loss = masked_loss(y_type, t_logits, type_w, args.loss_norm)
                s_loss = severity_loss(y_sev, s_logits)
            loss = t_loss + s_loss
        grads = tape.gradient(loss, model.trainable_variables)
        optimizer.apply_gradients(zip(grads, model.trainable_variables))
        return t_loss, s_loss

    best, best_weights, history = -1.0, None, []
    first_epoch, first_step, t_sum, s_sum, minutes_before = 1, 1, 0.0, 0.0, 0.0
    optimizer.build(model.trainable_variables)
    ckpt_dir = os.path.join(args.out, 'checkpoint')
    ckpt = tf.train.Checkpoint(model=model, optimizer=optimizer)
    manager = tf.train.CheckpointManager(ckpt, ckpt_dir, max_to_keep=1)
    best_path = os.path.join(ckpt_dir, 'best_weights.npz')
    progress_path = os.path.join(ckpt_dir, 'progress.json')
    if manager.latest_checkpoint and not args.resume:
        sys.exit(f'{ckpt_dir} holds an unfinished run: add --resume, or delete that folder to start again')
    if args.resume and manager.latest_checkpoint:
        with open(progress_path, encoding='utf-8') as f:
            saved = json.load(f)[os.path.basename(manager.latest_checkpoint)]
        ckpt.restore(manager.latest_checkpoint).assert_existing_objects_matched()
        first_epoch, first_step, t_sum, s_sum = saved['epoch'], saved['next_step'], saved['t_sum'], saved['s_sum']
        history, minutes_before = saved['history'], saved['minutes']
        if history:
            best = max(merit(h) for h in history)
            with np.load(best_path) as z:
                best_weights = [z[f'w{i}'] for i in range(len(z.files))]
        log(f'resumed: epoch {first_epoch}, step {first_step}')
    started = time.time()

    def checkpoint(epoch, next_step):
        """Weights, optimizer and position; the position is written first so a checkpoint always has one."""
        os.makedirs(ckpt_dir, exist_ok=True)
        number = int(ckpt.save_counter) + 1
        pos = {f'ckpt-{number}': {'epoch': epoch, 'next_step': next_step, 't_sum': t_sum, 's_sum': s_sum, 'history': history,
                                  'minutes': minutes_before + (time.time() - started) / 60}}
        if os.path.exists(progress_path):
            with open(progress_path, encoding='utf-8') as f:
                pos = {**{k: v for k, v in json.load(f).items() if k == f'ckpt-{number - 1}'}, **pos}
        with open(progress_path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(pos, f)
        os.replace(progress_path + '.tmp', progress_path)
        manager.save()

    since = None                                  # speed is measured from the first step after a (re)start
    for epoch in range(first_epoch, args.epochs + 1):
        order = np.random.RandomState(SEED + epoch).permutation(len(train))
        for step in range(first_step, per_epoch + 1):
            idx = order[(step - 1) * args.batch:step * args.batch]
            x = {k: tf.constant(v[idx]) for k, v in enc['train'].items()}
            t_loss, s_loss = train_step(x, tf.constant(y_types[idx]), tf.constant(y_sevs[idx]))
            t_sum += float(t_loss)
            s_sum += float(s_loss)
            since = since or (time.time(), epoch, step)
            if step % args.ckpt_every == 0 and step < per_epoch:
                checkpoint(epoch, step + 1)
            if step % min(200, args.ckpt_every) == 0:
                done = (epoch - since[1]) * per_epoch + step - since[2]
                rate = done * args.batch / max(time.time() - since[0], 1e-6)
                log(f'epoch {epoch} step {step}/{per_epoch}: type loss {t_sum / step:.4f}, '
                    f'severity loss {s_sum / step:.4f}, {rate:.1f} rows/s')
        t_prob, s_prob = predict(model, enc['val'], severity_loss=args.severity_loss)
        val, _ = scores(splits['val'], t_prob, s_prob, severity_rule)
        val['epoch'] = epoch
        history.append(val)
        log(f'epoch {epoch} validation: ' + json.dumps({k: round(v, 4) for k, v in val.items()}))
        combined = merit(val)
        if combined > best:
            best, best_weights = combined, model.get_weights()
            log(f'epoch {epoch} is the best so far; saving')
            save(model, tokenizer, args.out, {'status': 'training', 'best_epoch': epoch}, args.heads)
            os.makedirs(ckpt_dir, exist_ok=True)
            np.savez(best_path, **{f'w{i}': w for i, w in enumerate(best_weights)})
        first_step, t_sum, s_sum = 1, 0.0, 0.0
        if epoch < args.epochs:
            checkpoint(epoch + 1, 1)

    model.set_weights(best_weights)
    test = None
    if not args.skip_test:
        t_prob, s_prob = predict(model, enc['test'], severity_loss=args.severity_loss)
        test, (t_true, t_pred, s_true, s_pred) = scores(splits['test'], t_prob, s_prob, severity_rule)
    best_epoch = max(history, key=merit)['epoch']
    meta = {
        'model': 'MindVision profiling model v2',
        'version': '2.0',
        'base_model': BASE_MODEL,
        'type_labels': type_labels,
        'severity_labels': [] if args.heads == 'type' else SEVERITY_LABELS,
        'max_len': args.max_len,
        'learning_rate': args.lr,
        'loss_norm': args.loss_norm,
        **({} if args.type_loss == 'ce' else {'type_loss': args.type_loss, 'rdrop_alpha': args.rdrop_alpha}),
        **({} if args.severity_loss == 'ce' else {
            'severity_loss': args.severity_loss,
            'severity_output': 'CORN: severity_W/b give K-1 logits z_k, P(level > k | level > k-1) = sigmoid(z_k); '
                               'P(level > k) = running product; level = median of the distribution'}),
        **({} if args.heads == 'both' else {'heads': args.heads, 'note': {
            'severity': 'severity-only model: its type output was not trained; use it only as an ensemble severity_member',
            'type': 'type-only model: trained on type rows only; it has no severity output',
        }[args.heads]}),
        **({'severity_weights': [float(v) for v in sev_w.numpy()]} if args.severity_weights else {}),
        'trained_at': datetime.now().isoformat(timespec='seconds'),
        'training_minutes': round(minutes_before + (time.time() - started) / 60, 1),
        'epochs': args.epochs,
        'best_epoch': best_epoch,
        'rows': {n: len(d) for n, d in splits.items()},
        'validation_history': history,
        'test': test,
    }
    save(model, tokenizer, args.out, meta, args.heads)
    shutil.rmtree(ckpt_dir, ignore_errors=True)
    if test is None:
        log('done (test split not scored)')
        return
    report = {
        'type_report': classification_report(t_true, t_pred, labels=list(range(len(type_labels))),
                                             target_names=type_labels, output_dict=True, zero_division=0),
        'type_confusion': confusion_matrix(t_true, t_pred, labels=list(range(len(type_labels)))).tolist(),
    }
    if len(s_true):
        report.update(
            severity_report=classification_report(s_true, s_pred, labels=list(range(len(SEVERITY_LABELS))),
                                                  target_names=SEVERITY_LABELS, output_dict=True, zero_division=0),
            severity_confusion=confusion_matrix(s_true, s_pred, labels=list(range(len(SEVERITY_LABELS)))).tolist())
    with open(os.path.join(args.out, 'test_metrics.json'), 'w', encoding='utf-8') as f:
        json.dump({'summary': test, **report}, f, indent=2)
    log('test: ' + json.dumps({k: round(v, 4) for k, v in test.items()}))
    log('done')


if __name__ == '__main__':
    main()
