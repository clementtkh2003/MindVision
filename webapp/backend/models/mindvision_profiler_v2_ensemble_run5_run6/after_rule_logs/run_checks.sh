#!/bin/bash
# Checks on the run 5 + run 6 ensemble after its keep rule FAILED (check 6a), run at the user's request on 11 Dec 2026.
# Run from the repository root. Only the held-out test split, DepSign and the Hasan & Saquer sets count (the user's
# choice of 10 Dec 2026); evaluate_profiler.py and validate_external.py also score Hossain, Gaur, CounselChat and SAD,
# whose figures are ignored.
ENS=webapp/backend/models/mindvision_profiler_v2_ensemble_run5_run6
PY="webapp/venv/Scripts/python.exe -I"
LOG=$ENS/after_rule_logs
step() { echo "[$(date '+%H:%M:%S')] $1" | tee -a $LOG/steps.txt; }

step "1 suicide review cut-off on run 6's validation split"
$PY webapp/backend/choose_suicide_cutoff.py --model=$ENS --data=dataset/processed_profiler_v2_sev > $LOG/1_cutoff.log 2>&1 || { step "FAILED 1"; exit 1; }
grep -E 'chosen|^test|saved' $LOG/1_cutoff.log | tee -a $LOG/steps.txt

step "2 test split, the 8-issue posts (run 6 on the same posts: run 8's evaluation_run6_same_test.json)"
$PY webapp/backend/evaluate_profiler.py --model=$ENS --data=dataset/processed_profiler_v2_8issues > $LOG/2_evaluate_8issues.log 2>&1 || { step "FAILED 2"; exit 1; }
grep -E '^\[[0-9]\]|saved' $LOG/2_evaluate_8issues.log | tee -a $LOG/steps.txt

step "3 test split, all 13 types (run 6: models/mindvision_profiler_v2/evaluation.json)"
$PY webapp/backend/evaluate_profiler.py --model=$ENS --data=dataset/processed_profiler_v2_sev --out=evaluation_13types.json > $LOG/3_evaluate_13types.log 2>&1 || { step "FAILED 3"; exit 1; }
grep -E '^\[[0-9]\]|saved' $LOG/3_evaluate_13types.log | tee -a $LOG/steps.txt

step "4 latency back to back: run 6 alone, then the ensemble"
$PY webapp/backend/measure_profiler.py --model=webapp/backend/models/mindvision_profiler_v2_run6_sev > $LOG/4_latency_run6.log 2>&1 || { step "FAILED 4a"; exit 1; }
$PY webapp/backend/measure_profiler.py --model=$ENS > $LOG/4_latency_ensemble.log 2>&1 || { step "FAILED 4b"; exit 1; }
grep -E '^\[latency\]' $LOG/4_latency_run6.log $LOG/4_latency_ensemble.log | tee -a $LOG/steps.txt

step "5 external validation, tag _ens56 (Hasan gate: suicidal posts opening a case >= 92.56%)"
$PY webapp/backend/validate_external.py _ens56 --resume --model=$ENS > $LOG/5_external.log 2>&1 || { step "FAILED 5"; exit 1; }
grep -E 'saved|^model' $LOG/5_external.log | tee -a $LOG/steps.txt
step "done"
