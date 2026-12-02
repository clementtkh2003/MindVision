# MindVision system walkthrough (2 Dec 2026)

> **Status:** all 12 bugs in section 3 were fixed on 2 Dec 2026 and are checked by `webapp/tests/test_walkthrough_fixes.py` (41 checks) plus a browser re-check. The cosmetic items, the clean-up list and section 5 are still open. The three report spots these fixes affected were updated the same day (backup `FYP 2_backup_before_walkthrough_fixes.docx`): the PHQ-9 listing (alert title), the `questionnaire_message` listing ("A counselor has been told") and section 5.4.3.2 (the recalculation is a summary and no longer changes the client's level).

## 1. Interface compared with the 26 Nov 2026 backup

Backup used: `D:\Project Development\MindVision_full_backup_20261126.zip` (26 Nov 2026, 18:08). Every source file was compared by checksum; models, datasets, builds and the report were left out.

**Unchanged:** all page layouts and navigation, landing page, sign-up and login, forgot password, counselor dashboard, admin pages, chat, video call, resource library, profile, and every mobile screen except the four listed below.

**Changed (18 files):**

| Group | Files | What changed |
|---|---|---|
| Model | `backend/risk_analyzer.py`, `modules/assessment_module.py`, `modules/common.py`, `migrate_db.py` | Profiling model v2 (13 types + severity), standards engine, suicide review flag, 4 new DB columns |
| Result presentation | `templates/client_detail.html`, `static/style.css`, mobile `counselor_triage_screen.dart`, `app_theme.dart` | Counselor's client record: bar chart of type probabilities + one card per type; the same in the mobile Assessment History sheet |
| **DASS-21 (new client feature, added 26 Nov with profiling v2)** | `templates/client_dashboard.html`, `templates/my_progress.html`, `modules/progress_module.py`, mobile `assessment_hub_screen.dart`, `patient_dashboard.dart`, `progress_screen.dart`, `api_service.dart` | A third questionnaire button and form on the client dashboard, 3 DASS-21 rows in the "Latest check-in" card, 3 DASS-21 charts on My progress, a DASS-21 tab on mobile |
| Access | `modules/ai_profiling_module.py` | `/api/analyze` is now counselor/admin only |
| Dev setup only | `.claude/launch.json`, `CLAUDE.md` | Launch entries and notes |

So apart from the model and the result view, the one visible interface change is DASS-21 (the button, form and progress cards).

## 2. What was tested

| Check | Result |
|---|---|
| 13 automated test suites (`webapp/tests/`) | **370 / 370 checks passed** |
| Flutter `analyze` | 0 errors, 0 warnings, 28 info notes (deprecated `withOpacity`, `print` in a test file) |
| Flutter `build web` (compile check) | Built |
| Mobile API calls vs Flask routes | 58 / 58 match; every Socket.IO event the app sends has a server handler |
| Browser walkthrough on a throwaway database (`mindvision_walkthrough`, port 5050) | Details below |

**Walked through and working:** client sign-up (password mismatch caught, emailed code, age/gender/employment steps), journal draft and submit, PHQ-9 with crisis dialog (item 9 > 0), DASS-21 scoring (checked by hand: depression 26 Severe, anxiety 8 Mild, stress 22 Moderate), dashboard cards refreshing without reload, My progress charts, library, find a specialist + booking request, real-time chat (HTML escaped), video page with camera blocked, cancel session, change counselor (case back to the queue, notifications to all three people), session rating, counselor shared intake queue, notifications without condition types, journal type profile chart and cards, accept case, Phase 2 validation, re-classify (logged in triage history), progress notes, session outcome, admin add counselor, system health, feedback reports, library add/edit/delete (a `javascript:` link is refused), server refusing every action on a case that nobody has accepted yet.

Not covered: the mobile app on a real phone or emulator (none is set up). The mobile date problems below were confirmed by running the app's own Dart expressions on the server's real values.

## 3. Bugs to correct

| # | Severity | Where | Problem | Suggested fix |
|---|---|---|---|---|
| 1 | **High** | `webapp/modules/ai_profiling_module.py:108` | **"Recalculate AI profile" overwrites the client's risk level.** Walkthrough: counselor validated Moderate, re-classified to Mild, pressed Recalculate, and the level went back to Moderate with no triage-history entry. The same code can also lower a level (a Severe client with low scores becomes Mild or Minimal), which breaks the rule that only a counselor lowers a level. It also counts DASS-21 as "Other" and averages journal AI indexes with questionnaire percentages. | Make it display-only (score and trajectory, no write), or raise-only through `_raise_client_risk` with `log_triage_event` |
| 2 | **High (mobile)** | `mindvision_mobile/lib/screens/chat_screen.dart:202-203` | Chat bubbles loaded from the server fail to draw. `/api/chat` sends `"Wed, 02 Dec 2026 17:01:09 GMT"`; the app takes the second word (`"02"`) and calls `substring(0, 5)`, which throws `RangeError` (confirmed in Dart). | Fix the date format on the server (see 3–4); the app already expects `"2026-12-02 17:01:09"` |
| 3 | Medium | `webapp/templates/client_chat.html:73`, `client_detail.html:627` | Web chat times are 8 hours off: a message sent at 17:01 shows **01:01 AM** for both client and counselor. The server sends Malaysia local time labelled "GMT". | One app-wide JSON date format `YYYY-MM-DD HH:MM:SS` (local), and parse it as local time in these two lines |
| 4 | Medium | Client record (assessment history, progress notes), triage queue "Validated …"; mobile `counselor_triage_screen.dart:601`, `progress_screen.dart:181`, `counselor_progress_screen.dart:265` | Same cause: dates shown as "Wed, 02 Dec 2026 16:57:47 GMT" on the web, and only **"Wed,"** on mobile (Assessment History and progress notes). Triage history and notifications already show `2026-12-02 16:57`. | Fixed by the same change as 3 |
| 5 | Medium | `webapp/templates/client_dashboard.html:442` | Every PHQ-9, GAD-7 and DASS-21 item starts pre-selected at 0, so a skipped item is scored 0 without the client choosing it. That includes PHQ-9 item 9, the suicide question. The mobile forms make every item required. | No pre-selection; Submit only when every item is answered (as on mobile) |
| 6 | Low | `client_dashboard.html:613-620` | After a journal is submitted, the server deletes the draft but "Resume draft" stays on screen; clicking it puts the already-submitted text back, inviting a duplicate entry. | Hide the button and clear the stored draft on success |
| 7 | Low | `client_dashboard.html:565-571, 587-593, 613` | PHQ-9, GAD-7 and journal show nothing if the server refuses (DASS-21 does show an error). | Show the server's error message |
| 8 | Low | `client_dashboard.html` crisis dialog; `modules/common.py:509` | A client with no counselor yet is told "Your counselor has also been alerted" / "Your counselor has been told"; the alert actually went to the shared intake queue. The journal message already says "A counselor". | Say "A counselor" when none is assigned |
| 9 | Low | `templates/client_detail.html` | Before a case is accepted, the page shows Validate Phase 2, Re-classify, Recalculate, Add note, Send message and Video call; the server refuses each one ("Unauthorized"). The page also keeps polling chat (403 errors) and the trend chart stays empty ("Trajectory: Analyzing"). | Until accepted, show only "Accept case" and the read-only history |
| 10 | Low | `client_detail.html:234` | The Phase 2 "Safety rationale and treatment plan" box is pre-filled with the automated Phase 1 notes; if the counselor does not edit it, the AI text is saved as the counselor's own clinical notes (seen in the triage history). | Start the box empty and show the Phase 1 notes above it for reference |
| 11 | Low | Client record "Progress notes" form | The client can read progress notes (My progress, "Goals and milestones"), but the counselor's form ("Session notes and observations") does not say so. | Label it "Visible to the client", or add a private-note field |
| 12 | Low | `modules/assessment_module.py:481-482` | The PHQ-9 alert says "with Severe score (17/27)"; 17 is moderately severe, and Severe comes from item 9. Its title "Suicidal Ideation Flagged" sits in an unencrypted notification, unlike the "level only" rule for journal alerts. | "Critical triage alert: Severe PHQ-9 result (17/27)" |

**Cosmetic (optional):**

- Admin activity log mixes UTC (server start) with local times.
- The System health chart uses a serif font instead of Inter.
- Client session times show seconds ("10:00:00").
- The DASS-21 progress cards say "check in again in about two weeks"; DASS-21 covers the past week (its result message says "a week or two").
- With PHQ-9 plus three DASS-21 rows, the "Latest check-in" card is crowded at 1024 px. A layout change, so 3 design samples first.
- At a 1024 px window the triage table needs horizontal scrolling (Actions column cut off).
- The video page shows the raw error "NotAllowedError".
- The sign-up welcome notification is sent before the email is verified.

## 4. Clean-up

- `webapp/backend/risk_analyzer.py` docstring still says "256 tokens for the deployed model"; run 4 (deployed) uses 128.
- `.claude/launch.json` "pdf-view" points into a temporary scratchpad folder that Windows clears; remove it or point it at a project folder.
- 28 Flutter info notes (`withOpacity` deprecation); optional.

## 5. Still open from earlier work

- Report: section 5.5.5 says the test split was used once; five model runs have now been scored on it. The external validation section is not yet in the report.
- Live database: 3 re-analysed profiles (ca_id 16, 211 → Moderate; 188 → Severe) differ from what run 4 + the review flag now give. Needs a database backup and `backfill_profiles.py --redo --apply`.

## 6. Tests worth adding with the fixes

- Recalculate never lowers or silently changes a counselor-set level.
- Every API date field uses `YYYY-MM-DD HH:MM:SS`.
- Questionnaire forms refuse a submission with unanswered items.
