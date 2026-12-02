#!/bin/bash
# Checks run after deploying run 5 (256 tokens) on 2 Dec 2026. Run from anywhere.
cd "/d/Project Development/MindVision/webapp" || exit 1
PY=venv/Scripts/python.exe
L=backend/models/mindvision_profiler_v2/deploy_logs
S=$L/steps.txt
: > $S
for t in tests/test_*.py; do
  n=$(basename "$t" .py)
  if [ "$n" = test_viva_features ]; then env -u MV_SKIP_EMAIL_VERIFICATION $PY "$t" > "$L/$n.log" 2>&1
  else MV_SKIP_EMAIL_VERIFICATION=1 $PY "$t" > "$L/$n.log" 2>&1; fi
  echo "$(date +%H:%M) $n exit $?" >> $S
done
step() { name=$1; shift; "$@" > "$L/$name.log" 2>&1; echo "$(date +%H:%M) $name exit $?" >> $S; }
step evaluate_profiler $PY -I backend/evaluate_profiler.py
step choose_suicide_cutoff $PY -I backend/choose_suicide_cutoff.py
step suicide_review_check $PY -I backend/suicide_review_check.py
step style_probe $PY -I backend/style_probe.py backend/models/mindvision_profiler_v2
step label_check $PY -I backend/label_check.py backend/models/mindvision_profiler_v2 ../dataset/processed_profiler_v2
step measure_profiler $PY -I backend/measure_profiler.py
same=$($PY -I -c "
import json, sys
sys.path.insert(0, 'backend')
from clinical_standards import SUICIDE_REVIEW_PROBABILITY as P
c = json.load(open('backend/models/mindvision_profiler_v2/suicide_review_cutoff.json'))['chosen']['cutoff']
print('yes' if abs(c - P) < 1e-9 else 'no')" 2>/dev/null)
echo "$(date +%H:%M) cut-off unchanged: $same" >> $S
if [ "$same" = yes ]; then step validate_external $PY -I backend/validate_external.py _run5
else echo "$(date +%H:%M) external validation not run: the cut-off rule chose another value" >> $S; fi
echo "$(date +%H:%M) all done" >> $S
