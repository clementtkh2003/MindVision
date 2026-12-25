Checks run on the deployed model (run 13) after its deployment on 14 Dec 2026.

report_figures.py / report_figures.json / report_figures.log
  Figures for FYP 2.docx from the deployed RiskAnalyzer: app-path accuracy and confusion on
  dataset/processed_types_v3/test.csv (2,394 posts), the most common mix-ups, how often a second type is at
  15% or more, and the six measure_profiler.py sample journals through analyze_journal (triage level, reason).

style_probe_run2_test.json / style_probe.log
  style_probe.py on run 2's punctuated test file (--test=dataset/processed_profiler_v2_run2_test/test.csv),
  as for runs 4 and 6. That file's labels are 13-type indices and this model has 9 outputs, so its accuracy
  and per-type recall are meaningless; only "predictions changed" counts: 0.0 with contractions put back and
  0.0 with punctuation removed.
