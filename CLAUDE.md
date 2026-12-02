# MindVision

AI-Assisted Psychological Risk Profiling System (Final Year Project). Web app, AI engine and report; the web app uses one MySQL database:

| Part | Path | Stack |
|---|---|---|
| Web app + REST API | `webapp/` | Flask 3.1, Flask-SocketIO, PyMySQL, Jinja2 |
| AI Profiling Engine | `webapp/backend/` | TensorFlow 2.21, Hugging Face DistilBERT (profiling model v2) + standards engine |
| Report | `Documentation/FYP 2.docx` | Word; source articles in `Documentation/Artical/` |

Roles: **client** (patient), **counselor**, **admin**. Only clients can self-register (password typed twice, then a 6-digit code emailed to them must be entered before they can sign in; `user_email_verified`). "Forgot password?" (`/forgot_password`) emails a reset code; a reset revokes every other session. Admins create counselor accounts (`POST /api/admin/counselors`, "Add counselor" on the admin dashboard) with a starting password the counselor changes later; admin accounts come from `init_db.py`.

## Running

```bash
# Web app on http://localhost:5000 (also defined in .claude/launch.json as "mindvision")
webapp/venv/Scripts/python.exe webapp/app.py

# Reset and seed the database. Run from webapp/; this TRUNCATES every table.
cd webapp && venv/Scripts/python.exe init_db.py

# Upgrade an existing database to the current schema WITHOUT touching data (idempotent).
# Back up first: /c/xampp/mysql/bin/mysqldump.exe -u root mindvision > backup.sql
cd webapp && venv/Scripts/python.exe migrate_db.py

# Tests: each script builds and drops its own throwaway database. Older suites register clients,
# so they need MV_SKIP_EMAIL_VERIFICATION=1 (test_viva_features.py runs without it; test_walkthrough_fixes.py sets it itself).
cd webapp && MV_SKIP_EMAIL_VERIFICATION=1 venv/Scripts/python.exe tests/test_profiler_v2.py

# Profiling model v2: build data, train (~4 h on CPU), evaluate, then add profiles to past journals
webapp/venv/Scripts/python.exe -I webapp/backend/profiling_data.py
webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py
webapp/venv/Scripts/python.exe -I webapp/backend/evaluate_profiler.py
# Candidate model: kept apart, never scored on the test split; add --resume to continue after a stop. compare_candidate.py decides on validation only
webapp/venv/Scripts/python.exe -I webapp/backend/train_profiling_model.py --max-len 256 --out webapp/backend/models/mindvision_profiler_v2_run5_len256 --skip-test
webapp/venv/Scripts/python.exe -I webapp/backend/compare_candidate.py webapp/backend/models/mindvision_profiler_v2_run5_len256
webapp/venv/Scripts/python.exe -I webapp/backend/measure_profiler.py        # latency + sample journals (report)
webapp/venv/Scripts/python.exe -I webapp/backend/style_probe.py webapp/backend/models/mindvision_profiler_v2   # writing-style shortcut check
webapp/venv/Scripts/python.exe -I webapp/backend/external_overlap.py        # drop external posts that match training sources
webapp/venv/Scripts/python.exe -I webapp/backend/validate_external.py [_tag] [--resume]  # external validation (~2 h), run after external_overlap.py; --resume reuses sets an interrupted run with the same tag finished
webapp/venv/Scripts/python.exe -I webapp/backend/choose_suicide_cutoff.py   # re-choose the suicide review cut-off after retraining
webapp/venv/Scripts/python.exe -I webapp/backend/suicide_review_check.py    # the flag on psychiatrist-labelled users (Gaur)
cd webapp && venv/Scripts/python.exe backfill_profiles.py [--redo] [--apply]   # dry run without --apply; --redo after retraining
```

Keep test scripts in `webapp/tests/`, not the temp scratchpad: Windows clears the temp folder and the old suites were lost once.

The Flutter mobile app was removed from the system and the report on 2 Dec 2026 (web only for now). Its source is in `D:\Project Development\MindVision_archive_20261202\mindvision_mobile` and in `MindVision_full_backup_20261202.zip`; the server's mobile-only parts (bearer-token sign-in, `/api/mobile/*`, `/api/rtc/config`) went with it.

Seed logins: `admin@mindvision.com / admin123`, `counselor@mindvision.com / counselor123`, `client@mindvision.com / client123`.

Environment variables (all have dev defaults): `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `SECRET_KEY`, `MINDVISION_AES_KEY`, `FLASK_ENV`/`ENVIRONMENT` (`production` makes keys mandatory), `CORS_ORIGIN`, `MV_TURN_URL` / `MV_TURN_USERNAME` / `MV_TURN_CREDENTIAL` (optional TURN relay for video calls), `PORT` (default 5000).

The model loads from `webapp/backend/models/mindvision_profiler_v2/` (encoder + `heads.npz` + `labels.json`) and pre-warms at startup (about 10 s before the server answers). Without it the standards engine still runs, with no probabilities. The old 3-level model (`models/bert_risk_model/`, `train_bert_model.py`) is kept only for the before/after comparison in `evaluate_profiler.py`.

AI profiling v2 (`backend/risk_analyzer.py`, `backend/clinical_standards.py`):
- Training data (`backend/profiling_data.py`, splits in `dataset/processed_profiler_v2/`): Sarkar (2024), Low et al. (2020) Reddit Mental Health Dataset (13 files in `dataset/Reddit_MentalHealth_Low2020/`, md5-checked), Patricia health-anxiety posts, DepSeverity and DepSign (severity). DEPTWEET has tweet IDs only (no text), so only its level definitions are used. 1,485 of Sarkar's Stress posts are also DepSeverity posts, and DepSeverity rates 720 of them as depressed; `_type_rows` trains Sarkar Stress/Normal posts rated moderate/severe as Depression and leaves mild ones out (`summary.json` → `sarkar_posts_rated_by_depseverity`). The third run (`models/mindvision_profiler_v2_run3/`, without this rule) read everyday descriptions of depression as Stress; `backend/label_check.py <model_dir> <split_dir>` measures this (writes `label_check.json`, quoted in report 6.4.4). The deployed model is the fourth run.
- Severity correction (`backend/severity_calibration.py`, rule in its docstring, results in `models/mindvision_profiler_v2/severity_calibration_check.json`) was tried on 3 Dec 2026 and NOT kept: per-level offsets raised validation severity macro-F1 from 0.387 to 0.461 / 0.449 on held-out halves, but posts the experts rated Severe opened a case through the head less often (61.7% to 61.1%, 66.5% to 64.8%). The test split was not scored for it. A real fix needs retraining (more balanced severity data, ordinal loss).
- Run 5 (`models/mindvision_profiler_v2_run5_len256/`, 256 tokens, otherwise the same training) passed the validation-only keep rule in `compare_candidate.py` (`candidate_comparison.json`) and was deployed on 2 Dec 2026, then rolled back the same day at the user's request. Better: test type accuracy 78.62% (run 4: 76.75%), severity macro-F1 43.84% (39.93%), Hasan multi-class macro-F1 78.94% (77.45%), suicidality false alarms 22.5% (30.0%). Worse: Hasan suicidal posts opening a case 89.65% (92.56%; F2 0.874 against 0.884), Hasan depression recall 44.8% (59.4%), CounselChat depression 61.1% (72.9%), short texts. Suicidal risk AUC was the same (0.94). Its results and logs are in that folder (`external_validation_run5.json`, `deploy_logs/`). Run 4 was kept because of the external results, so for that choice those sets are no longer an independent check. The test split has now been scored by five runs.
- `RiskAnalyzer.max_len` comes from the model's `labels.json` (`max_len`, else 128); the windows, `evaluate_profiler.py` and `style_probe.py` use it, so a model trained at another length needs no code change.
- `backend/text_cleaning.py` cleans text identically for training and prediction, writes contractions out in full and removes punctuation, so the model sees only the words. Sarkar's Depression/Suicidal posts differ from every other source in style (contractions expanded; only 28–30% end with . ! ? against 62–82%). The first run (`models/mindvision_profiler_v2_run1/`) learned "apostrophe = not depression" (Suicidal risk recall 79% → 12% with contractions put back), the second (`..._run2/`) "full stops = not depression" (a plain depression journal read as 82% Stress). `style_probe.py` scores the test posts restyled both ways; `--cleaning=run1|run2` and `--test=<csv>` re-check the old runs. Changing the cleaning means rebuilding the data and retraining. The standards engine reads the raw journal text, not the cleaned text.
- One DistilBERT encoder, two heads: 13 type probabilities (Normal, Depression, Anxiety, Stress, Suicidal risk, Bipolar, Personality disorder, PTSD, Eating disorder, Substance use, ADHD, Autism, Psychosis), averaged over windows of the model's `max_len` (128 tokens for run 4, 32 shared between windows); and a text severity (Minimal..Severe), from the most severe window.
- External validation (`Testing Dataset/External validation/`: Hasan & Saquer 2025 multi-class and suicidality test files, CounselChat, SAD; 35,960 posts after `external_overlap.py` removed training overlap). Run 4 results are in `models/mindvision_profiler_v2/external_validation.json`. The rules are in the docstring of `validate_external.py`; do not train on these sets or pick thresholds from them, or they stop being validation.
- The standards engine grades every type with its own published standard (ICD-10 count rule + DEPTWEET for depression, GAD-7, DASS-21, C-SSRS + UMD signs + NICE NG225 note, DSM-5-TR manic criteria, ICD-11 personality, DSM-5-TR PTSD clusters/PCL-5, DSM-5-TR eating frequency/BMI + SCOFF, DSM-5-TR substance criteria count, DSM-5-TR ADHD/autism, DSM-5 psychosis dimensions), quoting the sentences it used. Recent questionnaires add their official bands within their recall period (PHQ-9/GAD-7 14 days, DASS-21 7 days); the higher level wins. Screens without levels (PCL-5, SCOFF) count as Moderate only as a review flag. ADHD and autism never raise the triage tier. Only first-person sentences count for C-SSRS steps; the separate crisis-language rule still escalates any suicide wording to Severe.
- Suicide review flag: Suicidal risk probability >= `SUICIDE_REVIEW_PROBABILITY` (0.20) makes that type at least Moderate, so a triage case opens even when no suicide wording is found; its reason says it is a MindVision flag, not a C-SSRS level. The value has the highest F2 on the validation split (`choose_suicide_cutoff.py`, `suicide_review_cutoff.json`); choose it again after retraining, never from the external sets. Added on 30 Nov 2026 because the external validation showed 20% of suicidal posts opening no case (`external_validation.json` is the run before it, `external_validation_after_suicide_review.json` the run after). Measured effect on cases opened: suicidal posts 80.0% → 92.6%, their non-suicidal comparison posts 27.3% → 30.0%, everyday control posts 1.2% → 3.7%, SAD one-sentence stressors and non-stressors 11.3% → 21.5%; the model is least reliable on one-sentence texts (only 4 Stress posts of 20 words or fewer in the validation split). The `minutes` in the second file includes a 2-hour pause.
- Wording rules: `sentences()` straightens curly apostrophes and `P()` also matches written-out forms ("do not" for "don't"), so write patterns with contractions. `_CRISIS_PATTERNS` in `risk_analyzer.py` is separate and has to list both.
- A type is profiled when its probability is at least 15% or its standard gives Mild or higher. The highest tier among risk types sets the journal's tier; demographics (Global Flourishing Study) move only the 0-1 risk index, never the tier.
- Stored per journal in `AIRiskProfile`: `risk_primary_condition`, `risk_profile_detail` (AES-encrypted JSON: types, per-type tier, standard, reasons, evidence, questionnaire bands), `risk_model_version`. `/api/journals` returns it decrypted as `risk_profile` (counselors/admins only); the client record page draws it (design A: bar chart + a card per type). `/api/analyze` is counselor/admin only. Notifications carry the level only, never the type (they are stored unencrypted).
- `backfill_profiles.py` re-analyses past journals: fills only the new columns, keeps saved levels and triage cases, marks the profile `reanalysed`; `--redo` replaces only such `reanalysed` profiles (never ones made at submission).

Email (`webapp/backend/mail_service.py`): set `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_FROM` (`MAIL_USE_SSL=1` for port 465) as environment variables or in `webapp/.mail.env` (template: `webapp/.mail.env.example`). Without `MAIL_SERVER` in development, every email (with its code) is appended to `webapp/dev_mail_outbox.log` instead; production refuses to send without it. Codes: 6 digits, stored hashed in `AuthCode`, 15 minutes, 5 attempts, one new code per minute. Old test scripts that register clients may set `MV_SKIP_EMAIL_VERIFICATION=1` (ignored in production).

## Backend layout

- `webapp/app.py` only wires things up: config, CORS, SocketIO, the 11 blueprints, latency hooks, error pages, and `LocalTimeJSONProvider`: JSON dates are local `YYYY-MM-DD HH:MM:SS` (the DB stores Malaysia time without a zone). Flask's default `... GMT` text shifted web chat times by 8 hours. In page scripts, show times with `localTime()` (base.html), never `new Date(value)` on the raw string.
- `webapp/modules/*_module.py` hold all routes (one blueprint each). `common.py` holds the shared pieces:
  - `get_db()` returns a pooled connection; always close it in `finally`.
  - `login_required`, `roles_required(...)` re-validate the account on every request (status + `user_token_version`).
  - `check_client_access(id, allow_unassigned_intake=False)` for viewing a client; `check_assigned_counselor_access(id)` for progress notes (counselor must own a non-archived triage case or have an upcoming agreed session, `UPCOMING_SESSION_SQL`; past sessions grant nothing; admins allowed).
  - Every JSON POST is checked by `reject_non_text_fields` (app.py): the body must be a JSON object and fields in `TEXT_FIELDS` (common.py) must be strings, else 400.
  - `resolve_assigned_counselor(cur, client_id)`: the one rule for "who is this client's counselor" (chat threads, profile).
  - `check_consultation_access(id)` for chat and video: client and assigned counselor only, admins refused.
  - `FEEDBACK_ELIGIBLE_SQL` (Appointment aliased `a`): a session can be rated once it was agreed, its start time has passed, and it has no feedback yet.
  - `perform_live_system_probe()` writes to `SystemHealthLog`.
- `webapp/backend/crypto_service.py`: `encrypt_text` / `decrypt_text` (AES-256-GCM, prefix `ENC::GCM::v1::`). Journals, chat, triage notes, vital notes and progress notes must be stored encrypted. The dev key lives in `webapp/.dev_aes_master.key`; regenerating it makes old records unreadable.
- `webapp/schema.sql` is the source of truth for tables (16 tables: the original 14 plus `AuthCode` and `TriageHistory`). New columns for existing tables also go in `NEW_COLUMNS` in `migrate_db.py`. The live database was migrated on 8 Nov 2026 (backup `Documentation/db_backup_before_verification_and_history_20261108.sql`) and on 26 Nov 2026 for profiling v2 and DASS-21 (backup `Documentation/db_backup_before_profiler_v2_20261126.sql`); its 18 re-analysed profiles were redone with the fourth model on 27 Nov 2026 (backup `Documentation/db_backup_before_profiler_v2_run4_20261127.sql`); its `Appointment.appoint_status` and `TriageRecord.triage_status` columns are wider than in schema.sql, so two speed-up indexes cannot be created there (the migration reports and skips them).
- Passwords: `generate_password_hash(..., method='pbkdf2:sha256')` (the report states PBKDF2-SHA256).
- Auth is the Flask session cookie only (no bearer tokens); `user_token_version` in the session revokes other sessions.

Real-time features (in `chat_module.py`, `register_socketio_events`):
- Chat: `join_chat`, `send_chat_message`, server broadcasts `new_message` to `room_<client>_<counselor>` (also for messages posted over REST, via `_broadcast_new_message`). Every chat socket event re-checks the account. `incoming_call` goes to the same room.
- Video (WebRTC): `rtc_join`, `rtc_offer`, `rtc_answer`, `rtc_ice_candidate`, `rtc_leave`; server emits `rtc_joined`, `rtc_peer_joined`, `rtc_peer_left`, `rtc_error`, `incoming_call`. The server only relays; media is peer-to-peer.

Risk tiers: Minimal, Mild, Moderate, Severe. Journals or questionnaires rated Moderate/Severe, or PHQ-9 item 9 > 0, open a Phase 1 `TriageRecord`; counselors validate in Phase 2.
- Phase 1 intakes nobody has accepted are in the shared queue for every counselor; once accepted, only that counselor sees the client.
- Triage history: every Phase 1 opening/raise (automated), acceptance, Phase 2 validation (who, level, vitals, clinical notes), re-classification (who, from, to, reason), archive and counselor change is logged with `log_triage_event` (`common.py`) into `TriageHistory` (notes encrypted). Shown as a timeline on the client page (`GET /api/triage/history/<client_id>`, same access as the assessment history). Validations from before 8 Nov 2026 were backfilled from the case records.
- The client dashboard cards refresh without a reload (`GET /api/client/dashboard_summary`, after each check-in/journal/booking and every 30 s).
- A new or still-unowned case is routed by `_route_counselor` (`assessment_module.py`): the client's current counselor, else the last counselor who took their case (even if archived) while that account is Active, unless that relationship ended with a counselor change. Otherwise it goes to the shared intake queue, so a client one counselor validated never appears for another.
- Change counselor (client: dashboard "Your counselor" card; `POST /api/client/change_counselor`): the current counselor's open cases become `Transferred` (closed like `Archived`, see `CLOSED_TRIAGE_SQL` in `common.py`), unstarted sessions with them are cancelled, and a new unowned Phase 1 case carrying the earlier notes and the client's reason goes to the shared queue. The counselor the client left cannot see or accept that intake (`client_left_counselor`). The new counselor sees assessments, progress notes and case notes; chat stays per (client, counselor) pair, so earlier messages are not shown.
- Journals, PHQ-9, GAD-7 and drafts are written by the client only (`_is_own_client_record`); draft types are `NLP_Journal`, `PHQ-9`, `GAD-7`, and a submit clears the matching draft. Counselors see completed assessments only, with each one's AI risk index or questionnaire score (`/api/journals` joins `AIRiskProfile`). A counselor may read, but not delete, an unassigned intake's history before accepting it (`allow_unassigned_intake=True`); the client page hides "Accept case" unless the latest case is unowned and Pending / Pending Validation.
- Past agreed sessions are closed by the counselor with `POST /api/appointment/<id>/outcome` (`Completed` or `No-show`); only Completed sessions can be rated. Sessions that have started cannot be cancelled; the client list carries `can_cancel`, the counselor list `needs_outcome`.
- Archiving a triage case: assigned counselor or admin only; a Severe case must be `Validated` (Phase 2) first; archiving ends triage-based access. Accepting a case creates no appointment.
- Automated results only ever raise `client_risk_level` and an open case's priority (`_raise_client_risk`, `_register_phase1_triage` in `assessment_module.py`); new notes are appended. Only a counselor (Phase 2 validation or reclassify) lowers it. "Recalculate AI profile" (`/api/ai/recalculate_profile`) is a summary only (EWMA score, trajectory, suggested level, `applied: false`) and never writes it. Counselors choose Mild, Moderate or Severe only (`COUNSELOR_LEVELS` in `triage_module.py`, enforced by the server and mirrored in the web dialogs); Minimal comes only from automated screening.
- Severe results, crisis language and PHQ-9 item 9 > 0 return `crisis_support` (Malaysian helplines), shown in a dialog.
- DASS-21 (Lovibond & Lovibond, 1995; public domain, items and scale must stay word-for-word as in `Documentation/Artical/DASS21_response_form_UNSW.pdf`): `POST /api/assessments/dass21/<client_id>` with 21 answers; subscales are doubled sums stored as JSON in `ClinicalAssessment.ca_subscale_scores` (`ca_total_score` is their sum); tier = most severe subscale band; Moderate/Severe opens Phase 1, Severe shows crisis contacts. Bands live in `SYMPTOM_BANDS` (`DASS-21 depression|anxiety|stress`), and `expand_questionnaire` turns one DASS-21 into three subscale rows for the dashboard card, progress page and the standards engine.
- Clients never see the triage tier or AI scores (based on the evidence review in `Documentation/MindVision_Feature_Research.docx`). They see PHQ-9/GAD-7 results as official bands in plain words (`symptom_band`, `questionnaire_message`, `latest_checkins` in `common.py`; PHQ-9 15–19 is "moderately severe" for the client, tier Moderate for triage). The journal response has only `client_message`; `/api/progress` sends clients questionnaire rows plus `journal_count`; the client's own `/api/profile` has `latest_checkins` and no `risk_level`. Counselors and admins still get tiers and scores.
- Admins cannot suspend themselves or the last active admin.
- Suspended or deactivated clients and archived cases leave the counselor's triage queue and invite list; their pending session requests are hidden, and accepting or inviting them is refused (409). Admins still see every client (`account_status` in `/api/triage_list`), and the client page shows an "Account suspended" badge.

## Web UI conventions

- Signed-in pages extend `templates/base.html` (sidebar app shell); public pages extend `public_base.html`.
- Theme is **lavender and white**. Use the tokens in `static/style.css` (`--primary #B19CD9`, `--primary-soft`, `--primary-strong`, `--border`, ...), never hard-coded colours.
- Icons: Tabler webfont (`<i class="ti ti-...">`). Font: Inter. Charts: Chart.js. No CSS framework.
- Escape user text with the shared `escapeHtml()` before inserting into the DOM.
- Questionnaire options start unanswered and every item must be answered (`collectAnswers`); never pre-select 0, or a skipped PHQ-9 item 9 would count as "not at all".
- The client record (`client_detail.html`) shows an action only when the server would allow it (`can_act`, `can_validate`, `can_manage_records`, `can_message` from `client_detail()` in `triage_module.py`); an unaccepted intake is read-only with an "Accept case" button.
- **Before any UI redesign, show the user 3 design samples first** (HTML files in `webapp/static/design_samples/`, opened in the browser pane through the `design-samples` launch configuration on port 8077, since file previews cannot load CDN scripts) and build only the one they pick.

## Testing in the browser pane

- Two roles at once: log one in on `http://localhost:5000` and the other on `http://127.0.0.1:5000` (separate cookies).
- To test without touching real data, seed a throwaway database (`DB_NAME=mindvision_walkthrough venv/Scripts/python.exe init_db.py` after creating it) and start the `mindvision-walkthrough` launch configuration (port 5050 on that database). Read verification and reset codes from `webapp/dev_mail_outbox.log`.
- The pane blocks camera/microphone. For video tests, feed `canvas.captureStream()` + an `AudioContext` oscillator as `localStream`, then emit `rtc_join`.
- The pane downloads PDFs instead of showing them; render with PDF.js instead.

## Working on the report (`Documentation/FYP 2.docx`)

- **Back up first**: `Documentation/FYP 2_backup_before_<change>.docx`. Check `Documentation/~$FYP 2.docx` and running `WINWORD` processes before saving; other sessions may also edit this file.
- Edit with python-docx at run level so formatting survives. Paragraph indices shift after inserts, so check each paragraph's opening words before changing it.
- Code listings are single paragraphs with `<w:br/>` line breaks (Consolas 8.5 pt, bordered); listings must be real excerpts of the current code.
- Equations are native Word OMML (`m:oMath`); never overwrite a paragraph that contains one, replace text spans around it instead.
- Citations are Harvard style, e.g. `(Russell & Norvig, 2021)`, `(Ng et al., 2018)`; the reference list is alphabetical with a hanging indent.
- Verify by exporting to PDF through Word COM (read-only) and viewing the pages.
- Captions are plain text in the `Caption` style. Refresh the TOC and lists through Word COM (open, `TablesOfContents`/`TablesOfFigures` `.Update()`, `Fields.Update()`, save), or the user presses Ctrl+A, F9.
- Chapter 5/6 flow diagrams are built from `Documentation/diagrams/src/figures.py` (HTML boxes and arrows, written from the code), rendered to PNG by `render.ps1` (Edge headless, 2x; run it from the PowerShell tool) and put into the report by `swap_into_report.py` (keeps the width, sets the height from the image). Edit the text in figures.py, never the PNGs. Figure 5.8 and 5.9 are separate images. Older versions are in `D:\Project Development\MindVision_archive_20261202\diagrams_before_rebuild_20261203`.
- Numbers in the report must come from real measurements; never invent results.

## Gotchas

- Windows + Git Bash: use `webapp/venv/Scripts/python.exe`; set `sys.stdout.reconfigure(encoding='utf-8')` when printing report text.
- A scratch file named `inspect.py` next to a script shadows the stdlib module; run helper scripts with `python -I`.
- `init_db.py` truncates all tables, so never run it against data you need.
- Stopping a background shell does not stop the `python.exe` it started; end that process too (check with `Get-CimInstance Win32_Process -Filter "Name='python.exe'"`).
- Tests that book sessions use `_day(n)` (n days from today); a fixed date fails once it is in the past, because the date check (400) runs before the access check (403).
- Latency figures depend on the laptop's state that day (run 4 measured 71.5 ms on 27 Nov 2026 but 125-155 ms on 2 Dec); compare models only when timed back to back.
