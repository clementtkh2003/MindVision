"""
Trains one MindVision run 7 model: a DistilBERT encoder that answers "does this text show <issue>?".

  presence head   2 classes (no / yes); the app reads the "yes" probability
  severity head   Minimal / Mild / Moderate / Severe, depression model only (expert-rated DepSeverity and DepSign posts)

Data: dataset/processed_issue_models_v3/<issue>/{train,val}.csv from profiling_data_v3.py. A row's label is -1 where
it is unknown, and the loss ignores it. Recipe as run 6: 3 epochs, batch 16, Adam 3e-5 with linear decay, 128 tokens,
class weights. The epoch with the best validation score (presence F1, plus severity macro-F1 for depression) is kept.
The test split is never scored here (compare_issue_models.py decides on validation first).

Run one issue:   webapp/venv/Scripts/python.exe -I webapp/backend/train_issue_model.py --issue Depression
Run all eight:   webapp/venv/Scripts/python.exe -I webapp/backend/train_issue_model.py --all
  (one process per issue, in turn; finished issues are skipped; an unfinished one continues from its checkpoint)
Smoke test:      ... --issue Stress --limit 200 --epochs 1 --out <tmp dir>
Writes webapp/backend/models/mindvision_issue_models_v3/<issue>/: encoder/, heads.npz, tokenizer files, labels.json,
training_log.txt
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '2')
os.environ.setdefault('HF_HUB_OFFLINE', '1')

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from profiling_data_v3 import ISSUES, OUT as DATA_DIR, SEVERITY_LABELS, SLUG  # noqa: E402

BASE_MODEL = 'distilbert-base-uncased'
MODELS_DIR = os.path.join(HERE, 'models', 'mindvision_issue_models_v3')
SEED = 42
VERSION = '3.0'


def issue_name(text):
    for i in ISSUES:
        if text.lower() in (i.lower(), SLUG[i]):
            return i
    sys.exit(f'unknown issue {text!r}; choose from {ISSUES}')


def is_done(out):
    path = os.path.join(out, 'labels.json')
    if not os.path.exists(path):
        return False
    with open(path, encoding='utf-8') as f:
        return json.load(f).get('status') == 'done'


def run_all(args):
    for issue in ISSUES:
        out = os.path.join(MODELS_DIR, SLUG[issue])
        if is_done(out):
            print(f'{issue}: already trained, skipped', flush=True)
            continue
        cmd = [sys.executable, '-I', os.path.abspath(__file__), '--issue', issue, '--resume',
               '--epochs', str(args.epochs), '--batch', str(args.batch), '--max-len', str(args.max_len)]
        print(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] {issue}: training', flush=True)
        code = subprocess.call(cmd)
        if code != 0:
            sys.exit(f'{issue}: training stopped with exit code {code}')
    print(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] all {len(ISSUES)} models trained', flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--issue')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--epochs', type=int, default=3)
    ap.add_argument('--batch', type=int, default=16)
    ap.add_argument('--max-len', type=int, default=128)
    ap.add_argument('--lr', type=float, default=3e-5)
    ap.add_argument('--limit', type=int, default=0, help='use only this many rows per split (smoke test)')
    ap.add_argument('--out')
    ap.add_argument('--data', default=DATA_DIR)
    ap.add_argument('--ckpt-every', type=int, default=200)
    ap.add_argument('--resume', action='store_true')
    args = ap.parse_args()
    if args.all:
        return run_all(args)
    if not args.issue:
        sys.exit('give --issue <name> or --all')
    issue = issue_name(args.issue)
    has_severity = issue == 'Depression'
    out = args.out or os.path.join(MODELS_DIR, SLUG[issue])
    if is_done(out):
        sys.exit(f'{out} already holds a finished model')

    import tensorflow as tf
    from sklearn.metrics import f1_score, roc_auc_score
    from transformers import AutoTokenizer, TFDistilBertModel
    from transformers.modeling_tf_utils import keras

    class IssueModel(keras.Model):
        def __init__(self, encoder):
            super().__init__()
            self.encoder = encoder
            self.drop_in = keras.layers.Dropout(0.1)
            self.pre = keras.layers.Dense(768, activation='relu', name='pre_classifier')
            self.drop_out = keras.layers.Dropout(0.2)
            self.presence_head = keras.layers.Dense(2, name='presence_head')
            self.severity_head = keras.layers.Dense(len(SEVERITY_LABELS), name='severity_head') if has_severity else None

        def call(self, inputs, training=False):
            hidden = self.encoder(input_ids=inputs['input_ids'], attention_mask=inputs['attention_mask'],
                                  training=training).last_hidden_state[:, 0]
            hidden = self.drop_out(self.pre(self.drop_in(hidden, training=training)), training=training)
            sev = self.severity_head(hidden) if has_severity else tf.zeros((tf.shape(hidden)[0], len(SEVERITY_LABELS)))
            return self.presence_head(hidden), sev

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

    def encode(tokenizer, texts):
        enc = tokenizer(list(texts), truncation=True, padding='max_length', max_length=args.max_len, return_tensors='np')
        return {'input_ids': enc['input_ids'].astype('int32'), 'attention_mask': enc['attention_mask'].astype('int32')}

    def predict(model, enc, batch=64):
        p_out, s_out = [], []
        for i in range(0, len(enc['input_ids']), batch):
            p, s = model({k: v[i:i + batch] for k, v in enc.items()}, training=False)
            p_out.append(tf.nn.softmax(p).numpy()[:, 1])
            s_out.append(tf.nn.softmax(s).numpy())
        return np.concatenate(p_out), np.concatenate(s_out)

    def scores(df, p_yes, s_prob):
        rows = df.present.values >= 0
        y, p = df.present.values[rows], p_yes[rows]
        out = {'presence_f1': float(f1_score(y, p >= 0.5, zero_division=0)),
               'presence_auc': float(roc_auc_score(y, p)) if len(set(y)) == 2 else None,
               'presence_accuracy': float(((p >= 0.5) == y).mean())}
        if has_severity:
            sr = df.severity.values >= 0
            out['severity_macro_f1'] = float(f1_score(df.severity.values[sr], s_prob[sr].argmax(1), average='macro',
                                                      labels=list(range(len(SEVERITY_LABELS))), zero_division=0))
        out['score'] = out['presence_f1'] + out.get('severity_macro_f1', 0.0)
        return out

    def save(model, tokenizer, meta):
        os.makedirs(out, exist_ok=True)
        model.encoder.save_pretrained(os.path.join(out, 'encoder'))
        tokenizer.save_pretrained(out)
        heads = {'pre_W': model.pre.kernel.numpy(), 'pre_b': model.pre.bias.numpy(),
                 'presence_W': model.presence_head.kernel.numpy(), 'presence_b': model.presence_head.bias.numpy()}
        if has_severity:
            heads.update(severity_W=model.severity_head.kernel.numpy(), severity_b=model.severity_head.bias.numpy())
        np.savez(os.path.join(out, 'heads.npz'), **heads)
        with open(os.path.join(out, 'labels.json'), 'w', encoding='utf-8') as f:
            json.dump(meta, f, indent=2)

    tf.random.set_seed(SEED)
    np.random.seed(SEED)
    os.makedirs(out, exist_ok=True)
    log_path = os.path.join(out, 'training_log.txt')

    def log(msg):
        line = f'[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}'
        print(line, flush=True)
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(line + '\n')

    folder = os.path.join(args.data, SLUG[issue])
    splits = {n: pd.read_csv(os.path.join(folder, f'{n}.csv')) for n in ('train', 'val')}
    if args.limit:
        splits = {n: d.head(args.limit) for n, d in splits.items()}
    train = splits['train']
    log(f'{issue}: data {os.path.abspath(folder)}; rows ' + ', '.join(f'{n} {len(d)}' for n, d in splits.items())
        + f'; epochs {args.epochs}, batch {args.batch}, max_len {args.max_len}, severity output {has_severity}')

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
    enc = {n: encode(tokenizer, d.text.astype(str)) for n, d in splits.items()}
    pres_w = tf.constant(class_weights(train.present.values, 2))
    sev_w = tf.constant(class_weights(train.severity.values, len(SEVERITY_LABELS)))
    log(f'presence weights {np.round(pres_w.numpy(), 2).tolist()}'
        + (f'; severity weights {np.round(sev_w.numpy(), 2).tolist()}' if has_severity else ''))
    y_pres, y_sev = train.present.values.astype('int32'), train.severity.values.astype('int32')
    per_epoch = int(np.ceil(len(train) / args.batch))

    model = IssueModel(TFDistilBertModel.from_pretrained(BASE_MODEL))
    model({k: v[:2] for k, v in enc['train'].items()})
    steps = args.epochs * per_epoch
    optimizer = keras.optimizers.Adam(learning_rate=keras.optimizers.schedules.PolynomialDecay(args.lr, steps, 0.0))

    @tf.function
    def train_step(x, yp, ys):
        with tf.GradientTape() as tape:
            p_logits, s_logits = model(x, training=True)
            p_loss = masked_loss(yp, p_logits, pres_w)
            s_loss = masked_loss(ys, s_logits, sev_w) if has_severity else tf.constant(0.0)
            loss = p_loss + s_loss
        grads = tape.gradient(loss, model.trainable_variables)
        optimizer.apply_gradients(zip(grads, model.trainable_variables))
        return p_loss, s_loss

    best, best_weights, history = -1.0, None, []
    first_epoch, first_step, p_sum, s_sum, minutes_before = 1, 1, 0.0, 0.0, 0.0
    optimizer.build(model.trainable_variables)
    ckpt_dir = os.path.join(out, 'checkpoint')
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
        first_epoch, first_step, p_sum, s_sum = saved['epoch'], saved['next_step'], saved['p_sum'], saved['s_sum']
        history, minutes_before = saved['history'], saved['minutes']
        if history:
            best = max(h['score'] for h in history)
            with np.load(best_path) as z:
                best_weights = [z[f'w{i}'] for i in range(len(z.files))]
        log(f'resumed: epoch {first_epoch}, step {first_step}')
    started = time.time()

    def checkpoint(epoch, next_step):
        os.makedirs(ckpt_dir, exist_ok=True)
        number = int(ckpt.save_counter) + 1
        pos = {f'ckpt-{number}': {'epoch': epoch, 'next_step': next_step, 'p_sum': p_sum, 's_sum': s_sum,
                                  'history': history, 'minutes': minutes_before + (time.time() - started) / 60}}
        if os.path.exists(progress_path):
            with open(progress_path, encoding='utf-8') as f:
                pos = {**{k: v for k, v in json.load(f).items() if k == f'ckpt-{number - 1}'}, **pos}
        with open(progress_path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(pos, f)
        os.replace(progress_path + '.tmp', progress_path)
        manager.save()

    since = None
    for epoch in range(first_epoch, args.epochs + 1):
        order = np.random.RandomState(SEED + epoch).permutation(len(train))
        for step in range(first_step, per_epoch + 1):
            idx = order[(step - 1) * args.batch:step * args.batch]
            x = {k: tf.constant(v[idx]) for k, v in enc['train'].items()}
            p_loss, s_loss = train_step(x, tf.constant(y_pres[idx]), tf.constant(y_sev[idx]))
            p_sum += float(p_loss)
            s_sum += float(s_loss)
            since = since or (time.time(), epoch, step)
            if step % args.ckpt_every == 0 and step < per_epoch:
                checkpoint(epoch, step + 1)
            if step % min(200, args.ckpt_every) == 0:
                done = (epoch - since[1]) * per_epoch + step - since[2]
                rate = done * args.batch / max(time.time() - since[0], 1e-6)
                log(f'epoch {epoch} step {step}/{per_epoch}: presence loss {p_sum / step:.4f}'
                    + (f', severity loss {s_sum / step:.4f}' if has_severity else '') + f', {rate:.1f} rows/s')
        p_yes, s_prob = predict(model, enc['val'])
        val = scores(splits['val'], p_yes, s_prob)
        val['epoch'] = epoch
        history.append(val)
        log(f'epoch {epoch} validation: ' + json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in val.items()}))
        if val['score'] > best:
            best, best_weights = val['score'], model.get_weights()
            log(f'epoch {epoch} is the best so far; saving')
            save(model, tokenizer, {'status': 'training', 'issue': issue, 'best_epoch': epoch})
            os.makedirs(ckpt_dir, exist_ok=True)
            np.savez(best_path, **{f'w{i}': w for i, w in enumerate(best_weights)})
        first_step, p_sum, s_sum = 1, 0.0, 0.0
        if epoch < args.epochs:
            checkpoint(epoch + 1, 1)

    model.set_weights(best_weights)
    meta = {
        'status': 'done',
        'model': f'MindVision issue model: {issue}',
        'version': VERSION,
        'issue': issue,
        'base_model': BASE_MODEL,
        'outputs': {'presence': ['no', 'yes'], 'severity': SEVERITY_LABELS if has_severity else None},
        'max_len': args.max_len,
        'trained_at': datetime.now().isoformat(timespec='seconds'),
        'training_minutes': round(minutes_before + (time.time() - started) / 60, 1),
        'epochs': args.epochs,
        'best_epoch': max(history, key=lambda h: h['score'])['epoch'],
        'rows': {n: len(d) for n, d in splits.items()},
        'validation_history': history,
        'data': os.path.relpath(folder, os.path.dirname(os.path.dirname(HERE))),
    }
    save(model, tokenizer, meta)
    shutil.rmtree(ckpt_dir, ignore_errors=True)
    log('done (test split not scored)')


if __name__ == '__main__':
    main()
