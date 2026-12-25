#!/bin/bash
# Run 11 checks, only if its keep rule (compare_run11_candidate.py) passes; before any deployment decision.
# Run from the repository root. The app would read run 6 for type and run 11 for severity: the folder
# mindvision_profiler_v2_run11_with_run6 (ensemble.json with severity_member). Only the held-out test split, DepSign
# and the Hasan & Saquer sets count (the user's choice of 10 Dec 2026); evaluate_profiler.py and validate_external.py
# also score Hossain, Gaur, CounselChat and SAD, whose figures are ignored. No new suicide cut-off: the flag reads only
# run 6's type output, so the deployed cut-off file (0.20) was copied into the combined folder.
R11=webapp/backend/models/mindvision_profiler_v2_run11_sevonly
COMBO=webapp/backend/models/mindvision_profiler_v2_run11_with_run6
PY="webapp/venv/Scripts/python.exe -I"
LOG=$R11/post_keep_logs
step() { echo "[$(date '+%H:%M:%S')] $1" | tee -a $LOG/steps.txt; }

step "1 test split, the 8-issue posts (run 6 on the same posts: run 8's evaluation_run6_same_test.json; severity 64.59% / 50.02%, DepSign 64.01% / 53.78%)"
$PY webapp/backend/evaluate_profiler.py --model=$COMBO --data=dataset/processed_profiler_v2_8issues > $LOG/1_evaluate_8issues.log 2>&1 || { step "FAILED 1"; exit 1; }
grep -E '^\[[0-9]\]|saved' $LOG/1_evaluate_8issues.log | tee -a $LOG/steps.txt

step "2 latency back to back: run 6, then run 6 + run 11 (150 ms journal-analysis target)"
$PY webapp/backend/measure_profiler.py --model=webapp/backend/models/mindvision_profiler_v2_run6_sev \
    --out="$(cd $COMBO && pwd -W)/measurements_run6_same_session.json" > $LOG/2_latency_run6.log 2>&1 || { step "FAILED 2a"; exit 1; }
$PY webapp/backend/measure_profiler.py --model=$COMBO > $LOG/2_latency_run11.log 2>&1 || { step "FAILED 2b"; exit 1; }
grep -E '^\[latency\]' $LOG/2_latency_run6.log $LOG/2_latency_run11.log | tee -a $LOG/steps.txt

step "3 external validation, tag _run11 (Hasan gate: suicidal posts opening a case >= 92.56%)"
$PY webapp/backend/validate_external.py _run11 --resume --model=$COMBO > $LOG/3_external.log 2>&1 || { step "FAILED 3"; exit 1; }
grep -E 'saved|^model' $LOG/3_external.log | tee -a $LOG/steps.txt
step "done"
