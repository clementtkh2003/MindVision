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


def masked_loss(labels, logits, weights):
    mask = tf.cast(labels >= 0, tf.float32)
    safe = tf.maximum(labels, 0)
    ce = tf.nn.sparse_softmax_cross_entropy_with_logits(labels=safe, logits=logits)
    w = tf.gather(weights, safe) * mask
    return tf.reduce_sum(ce * w) / tf.maximum(tf.reduce_sum(w), 1e-6)


def encode(tokenizer, texts, max_len):
    enc = tokenizer(list(texts), truncation=True, padding='max_length', max_length=max_len, return_tensors='np')
    return {'input_ids': enc['input_ids'].astype('int32'), 'attention_mask': enc['attention_mask'].astype('int32')}


def predict(model, enc, batch=64):
    t_out, s_out = [], []
    for i in range(0, len(enc['input_ids']), batch):
        t, s = model({k: v[i:i + batch] for k, v in enc.items()}, training=False)
        t_out.append(tf.nn.softmax(t).numpy())
        s_out.append(tf.nn.softmax(s).numpy())
    return np.concatenate(t_out), np.concatenate(s_out)


def scores(df, t_prob, s_prob):
    t_rows, s_rows = df.type.values >= 0, df.severity.values >= 0
    t_true, t_pred = df.type.values[t_rows], t_prob[t_rows].argmax(1)
    s_true, s_pred = df.severity.values[s_rows], s_prob[s_rows].argmax(1)
    return {
        'type_accuracy': float(accuracy_score(t_true, t_pred)),
        'type_macro_f1': float(f1_score(t_true, t_pred, average='macro')),
        'severity_accuracy': float(accuracy_score(s_true, s_pred)),
        'severity_macro_f1': float(f1_score(s_true, s_pred, average='macro')),
    }, (t_true, t_pred, s_true, s_pred)


def save(model, tokenizer, out, meta):
    os.makedirs(out, exist_ok=True)
    model.encoder.save_pretrained(os.path.join(out, 'encoder'))
    tokenizer.save_pretrained(out)
    np.savez(os.path.join(out, 'heads.npz'),
             pre_W=model.pre.kernel.numpy(), pre_b=model.pre.bias.numpy(),
             type_W=model.type_head.kernel.numpy(), type_b=model.type_head.bias.numpy(),
             severity_W=model.severity_head.kernel.numpy(), severity_b=model.severity_head.bias.numpy())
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
    type_labels = data_type_labels(args.data)
    log(f'data: {os.path.abspath(args.data)}; {len(type_labels)} types: {", ".join(type_labels)}')
    if args.limit:
        splits = {n: d.head(args.limit) for n, d in splits.items()}
    log(f'rows: ' + ', '.join(f'{n} {len(d)}' for n, d in splits.items()) + f'; epochs {args.epochs}, batch {args.batch}, max_len {args.max_len}')

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
    enc = {n: encode(tokenizer, d.text.astype(str), args.max_len) for n, d in splits.items()}
    train = splits['train']
    type_w = tf.constant(class_weights(train.type.values, len(type_labels)))
    sev_w = tf.constant(class_weights(train.severity.values, len(SEVERITY_LABELS)))
    log(f'type weights {np.round(type_w.numpy(), 2).tolist()}; severity weights {np.round(sev_w.numpy(), 2).tolist()}')

    y_types, y_sevs = train.type.values.astype('int32'), train.severity.values.astype('int32')
    per_epoch = int(np.ceil(len(train) / args.batch))

    model = Profiler(TFDistilBertModel.from_pretrained(BASE_MODEL), len(type_labels), len(SEVERITY_LABELS))
    model({k: v[:2] for k, v in enc['train'].items()})  # build the heads
    steps = args.epochs * per_epoch
    optimizer = keras.optimizers.Adam(learning_rate=keras.optimizers.schedules.PolynomialDecay(args.lr, steps, 0.0))

    @tf.function
    def train_step(x, y_type, y_sev):
        with tf.GradientTape() as tape:
            t_logits, s_logits = model(x, training=True)
            t_loss = masked_loss(y_type, t_logits, type_w)
            s_loss = masked_loss(y_sev, s_logits, sev_w)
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
            best = max(h['type_macro_f1'] + h['severity_macro_f1'] for h in history)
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
        t_prob, s_prob = predict(model, enc['val'])
        val, _ = scores(splits['val'], t_prob, s_prob)
        val['epoch'] = epoch
        history.append(val)
        log(f'epoch {epoch} validation: ' + json.dumps({k: round(v, 4) for k, v in val.items()}))
        combined = val['type_macro_f1'] + val['severity_macro_f1']
        if combined > best:
            best, best_weights = combined, model.get_weights()
            log(f'epoch {epoch} is the best so far; saving')
            save(model, tokenizer, args.out, {'status': 'training', 'best_epoch': epoch})
            os.makedirs(ckpt_dir, exist_ok=True)
            np.savez(best_path, **{f'w{i}': w for i, w in enumerate(best_weights)})
        first_step, t_sum, s_sum = 1, 0.0, 0.0
        if epoch < args.epochs:
            checkpoint(epoch + 1, 1)

    model.set_weights(best_weights)
    test = None
    if not args.skip_test:
        t_prob, s_prob = predict(model, enc['test'])
        test, (t_true, t_pred, s_true, s_pred) = scores(splits['test'], t_prob, s_prob)
    best_epoch = max(history, key=lambda h: h['type_macro_f1'] + h['severity_macro_f1'])['epoch']
    meta = {
        'model': 'MindVision profiling model v2',
        'version': '2.0',
        'base_model': BASE_MODEL,
        'type_labels': type_labels,
        'severity_labels': SEVERITY_LABELS,
        'max_len': args.max_len,
        'trained_at': datetime.now().isoformat(timespec='seconds'),
        'training_minutes': round(minutes_before + (time.time() - started) / 60, 1),
        'epochs': args.epochs,
        'best_epoch': best_epoch,
        'rows': {n: len(d) for n, d in splits.items()},
        'validation_history': history,
        'test': test,
    }
    save(model, tokenizer, args.out, meta)
    shutil.rmtree(ckpt_dir, ignore_errors=True)
    if test is None:
        log('done (test split not scored)')
        return
    report = {
        'type_report': classification_report(t_true, t_pred, labels=list(range(len(type_labels))),
                                             target_names=type_labels, output_dict=True, zero_division=0),
        'type_confusion': confusion_matrix(t_true, t_pred, labels=list(range(len(type_labels)))).tolist(),
        'severity_report': classification_report(s_true, s_pred, labels=list(range(len(SEVERITY_LABELS))),
                                                 target_names=SEVERITY_LABELS, output_dict=True, zero_division=0),
        'severity_confusion': confusion_matrix(s_true, s_pred, labels=list(range(len(SEVERITY_LABELS)))).tolist(),
    }
    with open(os.path.join(args.out, 'test_metrics.json'), 'w', encoding='utf-8') as f:
        json.dump({'summary': test, **report}, f, indent=2)
    log('test: ' + json.dumps({k: round(v, 4) for k, v in test.items()}))
    log('done')


if __name__ == '__main__':
    main()
