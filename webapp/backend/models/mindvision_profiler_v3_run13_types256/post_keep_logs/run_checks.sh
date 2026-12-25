#!/bin/bash
# Run 13 checks, only if its keep rule (compare_run13_candidate.py) keeps it; before any deployment decision.
# Written on 13 Dec 2026 during run 13's training, before the keep rule was applied. Run from the repository root.
# Types only (since 13 Dec 2026): a journal opens a case for crisis wording or Suicidal risk >= the cut-off.
# Deploy only with the user's agreement and both gates: test-split type accuracy >= 80.00% (step 3, first max_len
# tokens as every run is scored) and Hasan suicidal posts opening a case >= 88.57% at run 13's own cut-off (step 5;
# run 6's 89.57% under the same rule minus 1 point). Hasan multi-class is reported against run 6 (71.27%, macro-F1
# 0.773), not a gate. The cut-off comes first because steps 3 and 5 read the candidate's own cut-off file.
R13=webapp/backend/models/mindvision_profiler_v3_run13_types256
R6=webapp/backend/models/mindvision_profiler_v2_run6_sev
PY="webapp/venv/Scripts/python.exe -I"
LOG=$R13/post_keep_logs
R13W="$(cd $R13 && pwd -W)"
step() { echo "[$(date '+%H:%M:%S')] $1" | tee -a $LOG/steps.txt; }

step "1 suicide review cut-off on run 13's validation split (processed_types_v3)"
$PY webapp/backend/choose_suicide_cutoff.py --model=$R13 --data=dataset/processed_types_v3 > $LOG/1_cutoff.log 2>&1 || { step "FAILED 1"; exit 1; }
grep -E 'chosen|saved' $LOG/1_cutoff.log | tee -a $LOG/steps.txt

step "2 the app's reader equals the keep rule's reader (first 200 validation posts, difference < 1e-5)"
$PY $LOG/check_app_reader.py $R13 --n=200 > $LOG/2_reader.log 2>&1 || { step "FAILED 2"; tail -3 $LOG/2_reader.log | tee -a $LOG/steps.txt; exit 1; }
grep -E '^\[reader\]' $LOG/2_reader.log | tee -a $LOG/steps.txt

step "3 test split (2,394 posts, Normal + 8): run 13, then run 6 on the same posts"
$PY webapp/backend/evaluate_profiler.py --model=$R13 > $LOG/3_evaluate_run13.log 2>&1 || { step "FAILED 3a"; exit 1; }
$PY webapp/backend/evaluate_profiler.py --model=$R6 --out="$R13W/evaluation_run6_same_test.json" > $LOG/3_evaluate_run6.log 2>&1 || { step "FAILED 3b"; exit 1; }
grep -E '^\[[0-9]\]|saved' $LOG/3_evaluate_run13.log $LOG/3_evaluate_run6.log | tee -a $LOG/steps.txt

step "4 latency back to back: run 6, then run 13 (150 ms journal-analysis target)"
$PY webapp/backend/measure_profiler.py --model=$R6 --out="$R13W/measurements_run6_same_session.json" > $LOG/4_latency_run6.log 2>&1 || { step "FAILED 4a"; exit 1; }
$PY webapp/backend/measure_profiler.py --model=$R13 > $LOG/4_latency_run13.log 2>&1 || { step "FAILED 4b"; exit 1; }
grep -E '^\[latency\]' $LOG/4_latency_run6.log $LOG/4_latency_run13.log | tee -a $LOG/steps.txt

step "5 Hasan & Saquer sets, tag _run13 (gate: suicidal posts opening a case >= 88.57%)"
$PY webapp/backend/validate_external.py _run13 --resume --model=$R13 > $LOG/5_external.log 2>&1 || { step "FAILED 5"; exit 1; }
grep -E 'saved' $LOG/5_external.log | tee -a $LOG/steps.txt

step "6 gates"
$PY - "$R13W" <<'PYEOF' | tee -a $LOG/steps.txt
import json, os, sys
d = sys.argv[1]
ev = json.load(open(os.path.join(d, 'evaluation.json'), encoding='utf-8'))
ev6 = json.load(open(os.path.join(d, 'evaluation_run6_same_test.json'), encoding='utf-8'))
ex = json.load(open(os.path.join(d, 'external_validation_run13.json'), encoding='utf-8'))
acc = ev['test_type']['accuracy']
acc6 = ev6['test_type']['accuracy']
case = ex['hasan_suicidality']['detectors']['opens a case (crisis wording or the flag)']['recall']['share']
mc = ex['hasan_multiclass']
print(f"test-split type accuracy {acc:.4f} (run 6 {acc6:.4f}; gate >= 0.8000): {'PASS' if acc >= 0.80 else 'FAIL'}")
print(f"Hasan suicidal posts opening a case {case:.4f} at cut-off {ex['suicide_review_cutoff']} (gate >= 0.8857): {'PASS' if case >= 0.8857 else 'FAIL'}")
print(f"Hasan multi-class accuracy {mc['accuracy']['share']}, macro-F1 {mc['macro_f1']} (run 6 0.7127 / 0.7731; reported only)")
PYEOF
step "done"
