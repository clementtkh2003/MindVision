# MindVision improvement review (2 Dec 2026)

What was checked, and how:

- **Model.** The deployed model (run 4) was scored on the **validation split only**, using the app's own way of reading text (overlapping windows) and the probabilities already saved for runs 4 and 5. Nothing was retrained, and the test split and external sets were not touched. Results are in the scratchpad file `model_review.json`. These are estimates for deciding what to try next; they are not results to publish.
- **Web interface.** Every page for all three roles was opened at phone width (375 px) and at desktop width. An automatic check looked for sideways overflow, unlabeled inputs, small buttons and colour contrast.
- **Mobile interface.** The Flutter app was built for the web and signed in against the throwaway test database. It was not run on a real phone or emulator, so camera, video and push notifications were not checked.
- **Code.** About 8,200 lines of Flask code were scanned for long functions, SQL built from strings, error handling, polling and security settings. The 14 test suites (411 checks) all pass.

## 1. Top recommendations

| # | Area | Recommendation | Why (measured) | Effort |
|---|---|---|---|---|
| 1 | Mobile | Fix the dashboard "Upcoming Consultation" card | It shows the first appointment whatever its date or status. A completed June session appeared with a "Join Video Call" button | 30 min |
| 2 | Mobile | Hide "Quick demo access" in release builds | One tap signs in as Client, Counselor or **Admin** with the seed passwords | 15 min |
| 3 | Model | Correct the severity head's class balance (no retraining) | Severity macro-F1 rose from 0.387 to 0.461 / 0.449 on held-out halves of validation | ½ day + check |
| 4 | Web | Raise button and sidebar contrast | White on lavender is 2.43:1; WCAG AA needs 4.5:1 (3:1 for large text) | needs 3 design samples |
| 5 | Model | Give the severity head more, better-balanced training data | Training has 4,996 severity posts, only 232 Mild (4.6%); validation holds another 4,527 | retrain ~4 h |
| 6 | Model | Try averaging run 4 and run 5 | Type macro-F1 0.744 → 0.774 (95% CI +2.3 to +3.9 points); suicidal recall at the 20% flag 84.6% → 88.6% | ½ day + external check |
| 7 | Model | Add common wordings to the depression symptom rules | "I keep crying at night" and "I don't see the point of anything" count as 0 of 3 typical symptoms | 1 day + test |
| 8 | Engineering | Put the project in git | There is no version control; backups are 1–1.4 GB zip files | 1 hour |
| 9 | Web | Replace the 49 browser `alert`/`confirm` pop-ups with in-page messages | Inconsistent look; some browsers block them | 1–2 days |
| 10 | Web | Card layout for the triage and user tables on phones | On a 375 px screen the triage table is 891 px wide inside a 293 px box | needs design samples |

## 2. Model accuracy

### 2.1 Where the deployed model is weak (validation split, app path)

**Condition types:** accuracy 76.2%, macro-F1 74.4%.

| Type | Posts | F1 | Precision | Recall | Note |
|---|---|---|---|---|---|
| Stress | 90 | **0.436** | 0.330 | 0.644 | Predicted 176 times for 90 real posts (over-called) |
| Depression | 242 | **0.478** | 0.472 | 0.483 | Mostly confused with Suicidal risk |
| Suicidal risk | 299 | 0.666 | 0.627 | 0.709 | |
| Personality disorder | 283 | 0.702 | 0.719 | 0.686 | |
| Bipolar | 269 | 0.732 | 0.792 | 0.680 | |
| Others (Anxiety, PTSD, ADHD, Psychosis, Autism, Substance use, Eating disorder, Normal) | | 0.79–0.88 | | | |

- **Main confusion:** Depression and Suicidal risk, mixed up 113 times (67 + 46), which is 13% of all 850 errors. The other main mix-ups are Personality disorder read as Stress or Depression (18 each) and Bipolar read as Personality disorder (18).
- **Short texts:** macro-F1 is 0.632 for 1–20 words, against 0.755 for over 160 words. Client journals are often short.
- **Severity:** macro-F1 0.387.
  - **Mild:** F1 0.189 (29 validation posts; 232 training posts).
  - **Severe:** F1 0.269. Its recall is 70%, but it is called far too often.
  - 44% of severity errors are one level off.
  - Severity probabilities are poorly calibrated (calibration error 0.21; the type head's is 0.07).
- **Earlier external results for run 4:**
  - Depression recall 59% (Hasan multi-class) and 73% (CounselChat).
  - Short social-media posts are weak, e.g. Anxiety recall 20.5%.
- **Standards engine:** the ICD-10 symptom patterns miss everyday wording.
  - Depressed mood matches "crying every night" but not "keep crying at night".
  - Loss of interest has no pattern like "don't see the point of anything".

### 2.2 Suggestions, most promising first

**A. Correct the severity head's class balance (no retraining).**
- Add a fixed offset per severity level to the model's log-probabilities.
- Fitted on half of the validation split and measured on the other half (both ways round), macro-F1 rose from 0.387 to 0.461 and from 0.386 to 0.449.
- The offsets were similar both times (Minimal +0.8, Moderate +1.0 to +1.2, Severe −0.7 to −1.0), so the result is stable.
- **Before using it:** write the keep rule first, and check how many triage cases it removes (Moderate+ opens a case). Crisis wording and the suicide flag are separate and would not change.
- **Not recommended for the type head:** the same correction there was unstable between halves (−0.4 and +2.0 points) and lowered suicidal recall (85.0% → 78.9% on one half).

**B. More and better-balanced severity training data.**
- Training has 4,996 severity posts: Minimal 2,940, Mild 232, Moderate 1,192, Severe 632. Validation holds 4,527 (Moderate 2,250).
- Move part of the DepSign development set into training and keep a smaller validation set.
- Use an ordinal loss, which knows Mild < Moderate < Severe, e.g. CORAL (Cao, Mirjalili & Raschka, 2020), or class weights.
- This should help Mild and stop the over-calling of Severe. It needs a retrain of about 4 hours on this laptop.

**C. Average run 4 and run 5 (no retraining).**

| Option | Type macro-F1 | Suicidal recall at 20% | Severity macro-F1 |
|---|---|---|---|
| Run 4 (deployed) | 0.744 | 84.6% | 0.387 |
| Run 5 | 0.765 | 88.0% | 0.443 |
| Run 4 + run 5 averaged | **0.774** (CI +2.3 to +3.9 points vs run 4) | **88.6%** | 0.424 |
| Run 5 for texts over 160 words, else run 4 | 0.760 | 86.3% | 0.421 |

- **Cost:** two models in memory (about 260 MB each) and about twice the time per journal (each took 125–155 ms when timed on 2 Dec).
- **Risk:** run 5 lost safety recall on the external suicidality set. Keep the average only if its triage F2 on that set is not below run 4's. Those external sets have already been used once for the run 4 / run 5 choice.

**D. Train on short pieces of text.**
- During training, also feed random 32–128-token pieces of long posts, so the model sees short texts. This matches how the app reads windows, and targets the 0.632 macro-F1 on texts of 1–20 words.

**E. Treat Suicidal risk separately from the other types.**
- The type head picks one type per post (softmax), but suicidal posts are usually also depressed. That is where the 113 mix-ups come from.
- A separate yes/no suicide head, or multi-label training (several types allowed per post), would let a post be both. The review flag would then use its own calibrated probability.

**F. Stress.**
- Stress is the smallest type (1,247 training posts) and is over-called.
- A dedicated stress dataset such as Dreaddit (Turcan & McKeown, 2019) would help. Downloading it needs your approval.

**G. Standards engine coverage.**
- Measure how many real symptom sentences each pattern catches, using a small hand-labelled list of about 100 sentences.
- Then add common phrasings ("keep crying", "can't stop crying at night", "don't see the point of anything").
- Re-run `test_profiler_v2.py` and the label check afterwards.

**H. A mental-health language model.**
- MentalBERT / MentalRoBERTa (Ji et al., 2022) were trained further on mental-health Reddit text and did better than general BERT/RoBERTa on several mental-health classification sets.
- These models are gated: you have to accept their terms on Hugging Face to download them. They are larger than DistilBERT, so a GPU is advisable.

**I. Small calibration step.**
- A temperature of about 0.9 slightly improves type calibration on held-out data (0.068 → 0.061). Low priority.

**J. Evaluate on real journal text.**
- All training and testing data are Reddit posts, not journals.
- A small set of consented, counselor-labelled journals (100–200 entries) would give the first test on the text MindVision actually receives.
- Recording the counselor's agreed condition type at Phase 2 would build that set over time.

**Process for any new model:**
- Write the keep rule before training, and include triage recall (F2) on a held-out suicidality set. Run 5 passed a rule that only checked AUC.
- Create a new untouched test split; the current one has now been scored by five runs.

## 3. Interface

### 3.1 Web (all three roles)

**Accessibility**
- **Contrast:** white text on lavender `#B19CD9` (primary buttons, sidebar) is 2.43:1, below the WCAG AA minimum of 4.5:1 (3:1 for large text). Muted text is fine at 5.74:1. Keep the lavender theme but use the darker `--primary-strong` for button and sidebar backgrounds, or dark text on lavender. This changes the look, so **3 design samples first**.
- **Missing labels:** the journal box and the chat input have only placeholder text. Add an `aria-label`.
- **Small buttons:** "About me", "Video call", "Browse library" and the library filter chips are 27–32 px tall; touch screens need about 40–44 px.

**Phone layout**
- The triage table (counselor) and the user table (admin) need sideways scrolling. Show a card per row on small screens.
- On the counselor's phone view, the four statistics cards fill the whole first screen. Use a 2×2 grid.
- Page titles are cut off ("Triage and …", "Sy…").
- On the client record, condition cards are clipped on the right because of a 280 px minimum width. One-line CSS fix: `minmax(min(280px, 100%), 1fr)`.
- The assessment list scrolls inside the page (max-height 1100 px), which is awkward on a phone.

**Behaviour and consistency**
- Replace the 49 native `alert`/`confirm` pop-ups with one in-page toast and one confirm dialog.
- The counselor's "Risk and score trend" puts journal AI indexes, PHQ-9 and DASS-21 on one 0–100 line. Separate lines per measure, as on the client's progress page, would be clearer.
- The "A little about you" pop-up can open on top of an open questionnaire.
- Polling:
  - The admin system-health page asks the server for data every 3 s. Use 30 s and pause when the tab is hidden.
  - The counselor's chat polls every 5 s even though Socket.IO already pushes new messages.

**Left from the walkthrough (cosmetic)**
- UTC and local times mixed in the admin log.
- The system-health chart uses the default font instead of Inter.
- Seconds shown in session times.
- DASS-21 cards say "two weeks", but DASS-21 covers one week.
- The "Latest check-in" card is crowded with four rows.
- Raw "NotAllowedError" text on the video page.
- The welcome notification arrives before the email is verified.

### 3.2 Mobile app

- **Bug:** the "Upcoming Consultation" card uses `list.first` (`patient_dashboard.dart:54-59`). Filter it to agreed sessions from today onwards, nearest first, and show "Join Video Call" only for those.
- **Security:** the "Quick demo access" buttons (`login_screen.dart:278-325`) contain the seed passwords. Show them only in debug builds (`kDebugMode`).
- **Outdated wording:**
  - "AI Emotion Journal – NLP sentiment & distress analysis": the model no longer does sentiment analysis, and clients never see AI results.
  - "Type clinical consultation message…" is clinical jargon for a client.
  - Plain wording would match the web.
- **Look:** the app uses square corners and grey option chips; the web uses rounded lavender cards. Shared colour and radius values would make them feel like one product (design samples first).
- The Assessment Hub's fourth tab ("DASS-21") is cut off at phone width. It scrolls, but nothing shows that it is there. Use shorter tab labels.
- 28 info notes from the analyzer, mostly the deprecated `withOpacity`.
- **Confirmed working:** chat times now show correctly (16:55, 17:20) after today's date fix, and the questionnaires start unanswered.

## 4. Code and engineering

- **Version control:** none. Use git (with a private remote), one commit per change. It replaces zip backups and makes reviews and rollbacks easy.
- **Tests:** 14 Python suites (411 checks) all pass.
  - Missing: browser tests of the main flows (e.g. Playwright) and Flutter widget tests; the only Flutter test is a live API script.
  - A single command that runs everything would help.
- **SQL injection:** all 21 queries built with f-strings were checked. They only insert fixed SQL pieces or whitelisted column names; user values always go in as parameters. No problem found.
- **Security settings:**
  - Already in place: session cookies are HttpOnly, SameSite=Lax and Secure in production; sign-in is rate-limited; production refuses to start without keys.
  - Suggested extras: a CSRF token (several POST routes have no body), a Content-Security-Policy header, and the mobile demo buttons above.
- **Maintainability:**
  - Split the longest functions: `register_socketio_events` (234 lines), `admin_uptime_stats` (139), `change_counselor` (130), `reclassify_patient_risk` (127).
  - Move the 402 inline `style="…"` attributes into CSS classes.
  - The PHQ-9, GAD-7 and DASS-21 wording is copied in both web and mobile. Serving it from the server would keep the wording identical everywhere.
- **Small clean-ups:**
  - `print()` in the backend (11 calls) → `logging`.
  - Unused import `SERVER_START_TIME` in `app.py`.
  - Unused `counselorLine()` in `client_dashboard.html`.
- **Time zones:** the database stores local time with no zone. Today's JSON fix handles display. For deployment outside Malaysia, store UTC or set the MySQL time zone explicitly.
- **Disk:** six model folders of about 257 MB each (runs 1–3, the old 3-level model, runs 4 and 5). Once the report is final, archive the ones the report no longer needs outside the project.

## 5. Suggested order

1. **Quick fixes (about a day, no design change):** mobile upcoming card, demo buttons, the profile-card CSS clip, input labels, mobile wording, polling intervals, git.
2. **Interface changes (3 design samples first):** button and sidebar contrast, in-page messages instead of pop-ups, phone layouts for the tables, matching mobile styling.
3. **Model (pre-written keep rule each time):**
   - Severity correction (A).
   - Then the severity data rebalance with ordinal loss (B) and short-text training (D) in one retrain.
   - Then decide on the run 4 + run 5 average (C).
   - Then a separate suicide head (E) or a mental-health language model (H), which needs downloads you approve.

References: Cao, W., Mirjalili, V. & Raschka, S. (2020) *Rank consistent ordinal regression for neural networks with application to age estimation*, Pattern Recognition Letters, 140, 325–331. Ji, S. et al. (2022) *MentalBERT: Publicly available pretrained language models for mental healthcare*, LREC 2022. Turcan, E. & McKeown, K. (2019) *Dreaddit: A Reddit dataset for stress analysis in social media*, LOUHI workshop, EMNLP 2019.
