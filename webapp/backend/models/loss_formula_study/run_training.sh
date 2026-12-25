#!/usr/bin/env bash
# Runs 14 and 15 (loss formulas, 18 Dec 2026), one after the other, then each keep rule. Run from the repository root:
#   bash webapp/backend/models/loss_formula_study/run_training.sh
# After a stop, run it again: a finished model (labels.json without "status": "training") is skipped, an unfinished one
# continues with --resume, a finished comparison is not repeated.
set -u
PY=webapp/venv/Scripts/python.exe
LOG=webapp/backend/models/loss_formula_study/steps.txt
M=webapp/backend/models
step() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

finished() { [ -f "$1/labels.json" ] && ! grep -q '"status": "training"' "$1/labels.json"; }
resume_flag() { [ -d "$1/checkpoint" ] && echo --resume; }

R14=$M/mindvision_profiler_v2_run14_corn
if finished "$R14"; then step "run 14 already trained"; else
  step "run 14 training (CORN severity, run 6 recipe)"
  $PY -I webapp/backend/train_profiling_model.py --data dataset/processed_profiler_v2_sev --severity-loss corn \
      --out "$R14" --skip-test $(resume_flag "$R14") >> "$R14/train_stdout.log" 2>&1
  step "run 14 training exit $?"
fi
if finished "$R14" && [ ! -f "$R14/run14_candidate_comparison.json" ]; then
  step "run 14 keep rule"
  $PY -I webapp/backend/compare_run14_candidate.py "$R14" > "$R14/compare_stdout.log" 2>&1
  step "run 14 keep rule exit $?"
fi

R15=$M/mindvision_profiler_v3_run15_rdrop
if finished "$R15"; then step "run 15 already trained"; else
  step "run 15 training (R-Drop types, run 13 recipe)"
  $PY -I webapp/backend/train_profiling_model.py --data dataset/processed_types_v3 --heads type --max-len 256 \
      --type-loss rdrop --out "$R15" --skip-test $(resume_flag "$R15") >> "$R15/train_stdout.log" 2>&1
  step "run 15 training exit $?"
fi
if finished "$R15" && [ ! -f "$R15/run15_candidate_comparison.json" ]; then
  step "run 15 keep rule"
  $PY -I webapp/backend/compare_run15_candidate.py "$R15" > "$R15/compare_stdout.log" 2>&1
  step "run 15 keep rule exit $?"
fi
step "done"
