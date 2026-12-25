#!/bin/bash
# Run 12 checks, only if its keep rule (compare_run12_candidate.py) passes; before any deployment decision.
# Run from the repository root. The app would read run 12 for type and run 6 for severity: the folder
# mindvision_profiler_v2_run12_with_run6 (ensemble.json with severity_member). Only the held-out test split, DepSign
# and the Hasan & Saquer sets count (the user's choice of 10 Dec 2026); evaluate_profiler.py and validate_external.py
# also score Hossain, Gaur, CounselChat and SAD, whose figures are ignored. The cut-off comes first because the later
# steps read the combined folder's own cut-off file.
R12=webapp/backend/models/mindvision_profiler_v2_run12_typeonly
COMBO=webapp/backend/models/mindvision_profiler_v2_run12_with_run6
PY="webapp/venv/Scripts/python.exe -I"
LOG=$R12/post_keep_logs
step() { echo "[$(date '+%H:%M:%S')] $1" | tee -a $LOG/steps.txt; }

step "1 suicide review cut-off on run 6's validation split, read through run 12"
$PY webapp/backend/choose_suicide_cutoff.py --model=$COMBO --data=dataset/processed_profiler_v2_sev > $LOG/1_cutoff.log 2>&1 || { step "FAILED 1"; exit 1; }
grep -E 'chosen|^test|saved' $LOG/1_cutoff.log | tee -a $LOG/steps.txt

step "2 test split, the 8-issue posts (run 6 on the same posts: run 8's evaluation_run6_same_test.json)"
$PY webapp/backend/evaluate_profiler.py --model=$COMBO --data=dataset/processed_profiler_v2_8issues > $LOG/2_evaluate_8issues.log 2>&1 || { step "FAILED 2"; exit 1; }
grep -E '^\[[0-9]\]|saved' $LOG/2_evaluate_8issues.log | tee -a $LOG/steps.txt

step "3 test split, all 13 types (run 6: models/mindvision_profiler_v2/evaluation.json)"
$PY webapp/backend/evaluate_profiler.py --model=$COMBO --data=dataset/processed_profiler_v2_sev --out=evaluation_13types.json > $LOG/3_evaluate_13types.log 2>&1 || { step "FAILED 3"; exit 1; }
grep -E '^\[[0-9]\]|saved' $LOG/3_evaluate_13types.log | tee -a $LOG/steps.txt

step "4 latency back to back: run 6, then run 12 + run 6 (150 ms journal-analysis target)"
$PY webapp/backend/measure_profiler.py --model=webapp/backend/models/mindvision_profiler_v2_run6_sev \
    --out="$(cd $COMBO && pwd -W)/measurements_run6_same_session.json" > $LOG/4_latency_run6.log 2>&1 || { step "FAILED 4a"; exit 1; }
$PY webapp/backend/measure_profiler.py --model=$COMBO > $LOG/4_latency_run12.log 2>&1 || { step "FAILED 4b"; exit 1; }
grep -E '^\[latency\]' $LOG/4_latency_run6.log $LOG/4_latency_run12.log | tee -a $LOG/steps.txt

step "5 external validation, tag _run12 (Hasan gate: suicidal posts opening a case >= 92.56%)"
$PY webapp/backend/validate_external.py _run12 --resume --model=$COMBO > $LOG/5_external.log 2>&1 || { step "FAILED 5"; exit 1; }
grep -E 'saved|^model' $LOG/5_external.log | tee -a $LOG/steps.txt
step "done"
