#!/bin/bash
# Checks run after deploying run 6 (severity-rebalanced data) on 3 Dec 2026, at the user's request although the
# keep rule in compare_severity_candidate.py failed check 5b. Order: test suites, suicide cut-off (validation only),
# external validation with the gate stated in advance, then the test split and the other report checks.
cd "/d/Project Development/MindVision/webapp" || exit 1
PY=venv/Scripts/python.exe
M=backend/models/mindvision_profiler_v2
L=$M/deploy_logs
S=$L/steps.txt
: > $S
for t in tests/test_*.py; do
  n=$(basename "$t" .py)
  if [ "$n" = test_viva_features ]; then env -u MV_SKIP_EMAIL_VERIFICATION $PY "$t" > "$L/$n.log" 2>&1
  else MV_SKIP_EMAIL_VERIFICATION=1 $PY "$t" > "$L/$n.log" 2>&1; fi
  echo "$(date +%H:%M) $n exit $?" >> $S
done
step() { name=$1; shift; "$@" > "$L/$name.log" 2>&1; echo "$(date +%H:%M) $name exit $?" >> $S; }
step choose_suicide_cutoff $PY -I backend/choose_suicide_cutoff.py
same=$($PY -I -c "
import json, sys
sys.path.insert(0, 'backend')
from clinical_standards import SUICIDE_REVIEW_PROBABILITY as P
c = json.load(open('$M/suicide_review_cutoff.json'))['chosen']['cutoff']
print('yes' if abs(c - P) < 1e-9 else 'no ' + str(c))" 2>/dev/null)
echo "$(date +%H:%M) cut-off unchanged: $same" >> $S
if [ "$same" = yes ]; then
  step validate_external $PY -I backend/validate_external.py _run6
  gate=$($PY -I -c "
import json
d = json.load(open('$M/external_validation_run6.json'))['hasan_suicidality']['detectors']['opens triage (Moderate or Severe)']['recall']['share']
print(f'{d:.4f}', 'PASS' if d >= 0.9256 - 0.01 else 'FAIL')" 2>/dev/null)
  echo "$(date +%H:%M) suicide gate (Hasan suicidal posts opening a case >= 91.56%): $gate" >> $S
else echo "$(date +%H:%M) external validation not run: the cut-off rule chose another value" >> $S; fi
step evaluate_profiler $PY -I backend/evaluate_profiler.py
step suicide_review_check $PY -I backend/suicide_review_check.py
step style_probe $PY -I backend/style_probe.py $M
step label_check $PY -I backend/label_check.py $M ../dataset/processed_profiler_v2_sev
step measure_profiler $PY -I backend/measure_profiler.py
echo "$(date +%H:%M) all done" >> $S
