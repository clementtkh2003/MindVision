#!/bin/bash
# Run 8 checks after its keep rule passed (8 Dec 2026), before any deployment decision. Run from the repository root.
# Order: test split (run 8, then run 6 on the same 8-issue posts), suicide cut-off on validation, Gaur users, external sets.
R8=webapp/backend/models/mindvision_profiler_v2_run8_8issues
D8=dataset/processed_profiler_v2_8issues
PY="webapp/venv/Scripts/python.exe -I"
LOG=$R8/post_keep_logs
step() { echo "[$(date '+%H:%M:%S')] $1" | tee -a $LOG/steps.txt; }

step "1 test split, run 8"
$PY webapp/backend/evaluate_profiler.py --model=$R8 --data=$D8 > $LOG/1_evaluate_run8.log 2>&1 || { step "FAILED 1"; exit 1; }
grep -E '^\[[0-9]\]|saved' $LOG/1_evaluate_run8.log | tee -a $LOG/steps.txt

step "2 test split, run 6 (deployed) read through Normal + 8"
$PY webapp/backend/evaluate_profiler.py --model=webapp/backend/models/mindvision_profiler_v2 --data=$D8 \
    --out="$(cd $R8 && pwd -W)/evaluation_run6_same_test.json" > $LOG/2_evaluate_run6.log 2>&1 || { step "FAILED 2"; exit 1; }
grep -E '^\[[0-9]\]|saved' $LOG/2_evaluate_run6.log | tee -a $LOG/steps.txt

step "3 suicide review cut-off on run 8's validation split"
$PY webapp/backend/choose_suicide_cutoff.py --model=$R8 --data=$D8 > $LOG/3_cutoff.log 2>&1 || { step "FAILED 3"; exit 1; }
grep -E 'chosen|^test|saved' $LOG/3_cutoff.log | tee -a $LOG/steps.txt

step "4 Gaur users (suicide review flag)"
$PY webapp/backend/suicide_review_check.py --model=$R8 > $LOG/4_gaur.log 2>&1 || { step "FAILED 4"; exit 1; }

step "5 external validation, tag _run8"
$PY webapp/backend/validate_external.py _run8 --resume --model=$R8 > $LOG/5_external.log 2>&1 || { step "FAILED 5"; exit 1; }
grep -E 'saved|^model' $LOG/5_external.log | tee -a $LOG/steps.txt
step "done"
