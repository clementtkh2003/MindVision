# -*- coding: utf-8 -*-
"""Builds the source-code zip for the final FYP2 submission.
Takes every file git would track under webapp/ (tracked, or new and not ignored), plus the deployed model's weights
so the system runs, and SOURCE_README.md as README.md at the top. Leaves out the venv, datasets, other runs'
weights, databases, the dev encryption key, the mail settings and the dev mail outbox (checked below).
Usage (from the repository root): python -I Submission/sources/package_source.py <out.zip>"""
import os, subprocess, sys, zipfile

OUT = sys.argv[1]
ROOT = os.getcwd()
TOP = 'MindVision_Source'
files = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], capture_output=True,
                       check=True).stdout.decode('utf-8').split('\0')
files = [f for f in files if f and (f.startswith('webapp/') or f == '.gitignore') and os.path.isfile(f)]
model = 'webapp/backend/models/mindvision_profiler_v2'
for dirpath, _, names in os.walk(os.path.join(model, 'encoder')):
    files += [os.path.relpath(os.path.join(dirpath, n), ROOT).replace(os.sep, '/') for n in names]
files.append(model + '/heads.npz')
# Run 6, the depression severity shown on Depression journals (19 Dec 2026): its weights are git-ignored too
for dirpath, _, names in os.walk(os.path.join(model, 'severity_run6', 'encoder')):
    files += [os.path.relpath(os.path.join(dirpath, n), ROOT).replace(os.sep, '/') for n in names]
files.append(model + '/severity_run6/heads.npz')
if 'webapp/schema.sql' not in files: files.append('webapp/schema.sql')   # the table definitions (in git since 26 Dec 2026)
files = sorted(set(files))

FORBIDDEN = ('.dev_aes_master.key', 'webapp/.mail.env', 'dev_mail_outbox.log', '/venv/', '/recovery/',
             'Test_Accounts')
for f in files:
    assert not any(b in f for b in FORBIDDEN) or f.endswith('.mail.env.example'), f
    assert not f.endswith(('.sql', '.zip', '.log')) or f == 'webapp/schema.sql', f
for f in files:
    if f.endswith(('.py', '.html', '.js', '.css', '.json', '.md', '.txt', '.sh', '.example')):
        with open(f, 'rb') as fh:
            assert b'clementtkh' not in fh.read(), f        # no personal email in the code

with zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    z.write(os.path.join('Submission', 'sources', 'SOURCE_README.md'), f'{TOP}/README.md')
    for f in files:
        z.write(f, f'{TOP}/{f}')
size = os.path.getsize(OUT)
print(f'{len(files)} files, {size / 1e6:.1f} MB -> {OUT}')
