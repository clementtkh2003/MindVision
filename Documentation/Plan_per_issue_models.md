# Plan: one model per mental health issue (run 7)

Written 7 Dec 2026, before any training. Nothing below has been run yet except the backup.

## 0. Already done

- The deployed model (run 6) was copied to `webapp/backend/models/mindvision_profiler_v2_backup_20261207_run6/`. All 42 files have the same md5 as the originals. The run 4 and run 6 candidate folders are also still on disk.
- Before starting, the current work (run 6, the report changes, the anxiety rules) should be committed, so the new work starts from a clean point. Nothing is committed yet.

## 1. The 8 issues and the data for each

| # | Issue | Training data we have | To download | Severity standard | Severity learned from expert labels? |
|---|---|---|---|---|---|
| 1 | Depression | Sarkar Depression (15,404 posts), DepSeverity (4 levels), DepSign (3 levels) | Low 2020 r/depression (about 20,000 posts) | ICD-10 count rule + DEPTWEET, PHQ-9 bands | Yes: DepSeverity and DepSign |
| 2 | Anxiety | Sarkar Anxiety (3,888), Patricia health anxiety | Low 2020 r/anxiety (~19,000), r/healthanxiety (~4,000), r/socialanxiety (~11,000) | GAD-7, DASS-21 anxiety | No such data exists; wording rules |
| 3 | Stress | Sarkar Stress (2,669) | Dreaddit (Turcan & McKeown, 2019): 3,553 Reddit passages that annotators labelled stress / not stress. **Correction after download:** 3,079 of them were already in run 6's data (Sarkar's Stress posts are Dreaddit's stressed passages, and DepSeverity rated the same passages), so Dreaddit adds only about 370 new stressed passages. Its use is that each passage now has both a stress label and a depression level. Run 7 has 2,325 stress positives for training. | DASS-21 stress | No; wording rules |
| 4 | Suicidal risk | Sarkar Suicidal (10,653) | Low 2020 r/SuicideWatch (~19,000) | C-SSRS + UMD signs, crisis language, review flag | No. Gaur (C-SSRS, 500 users) stays the independent check |
| 5 | Substance use | Low r/addiction (4,099), r/alcoholism (3,087) | Low 2018 files (small) | DSM-5-TR criteria count | No; wording rules |
| 6 | Schizophrenia (psychosis) | Low r/schizophrenia (4,281) | Low 2018 file (small) | DSM-5 psychosis dimensions | No; wording rules |
| 7 | Children's mental health problems | none | none suitable | — | — |
| 8 | Dementia | none | none suitable | — | — |

Issues 7 and 8 cannot be trained from journals:

- **Children's mental health problems** is an age group, not one condition. NHMS measured it from parents' answers about children aged 5–15. MindVision's journals are written by the clients themselves, and there is no dataset of children's own writing labelled this way.
- **Dementia** is diagnosed with cognitive tests (MMSE, MoCA), not from mood journals. The only text data, DementiaBank, consists of transcripts of people describing a picture aloud. It is open to members only, and its site says it is under review. A model trained on it would learn that picture task, not dementia in a journal.

**Recommended replacements: Bipolar and PTSD.**

- Both have data: Bipolar has Sarkar (2,877) + Low r/bipolarreddit (2,720); PTSD has Low r/ptsd (4,483).
- Both already have standards in the engine: the DSM-5-TR manic criteria; the DSM-5-TR PTSD clusters and PCL-5.
- Both can raise the triage tier.
- The alternative is the next two on the Malaysian list, autism and ADHD. They have data too, but in MindVision they never raise the triage tier.

Severity labelled by experts exists only for depression. I could label the other issues' posts by running the wording rules on them and train on that. But the model would only learn to copy the rules, and its "accuracy" would measure agreement with the rules, not with experts. So the other issues keep their severity from their standards, as now.

## 2. How a journal will be analysed

1. The text is cleaned (`text_cleaning.py`, unchanged) and given to each of the 8 models.
2. **Probability:** each model gives the chance that its issue is present (0–100%).
   - The 8 chances are independent and do not add up to 100%, so a journal can be high for depression and anxiety at once.
   - The current model cannot do this, because its 13 probabilities compete (report 6.4.7 and 7.6).
3. **Cut-off:** each issue has its own cut-off, chosen on the validation split. That is the best F1 for most issues, and the best F2 for suicidal risk, as now.
4. **Severity of each issue:** the highest of these:
   - that issue's standard, from the wording and recent questionnaires;
   - for depression only, the depression model's learned severity;
   - the suicide review flag.
5. **Graph:** the client record's bar chart shows the 8 chances. The label will say they are separate chances, not shares of 100%.
   - This keeps the current chart design, so no design samples are needed.
   - If a new kind of graph is wanted, 3 design samples come first.
6. **Types without a model:** Personality disorder, Eating disorder, ADHD and Autism get no model.
   - The standards engine still grades them from the wording, with no probability.
   - Trade-off: the current model finds eating disorder posts with F1 0.88; afterwards only the wording rules would catch them.

## 3. Training

- **Model:** each issue gets its own fine-tuned DistilBERT, with the same cleaning and 128-token windows as run 6, in `webapp/backend/models/mindvision_issue_models_v3/<issue>/`.
- **Positives:** that issue's posts.
- **Negatives:** Normal posts plus other issues' posts, about 2 negatives per positive. Extra weight goes to the issues that are easily confused: Depression, Suicidal risk, Stress and Anxiety.
- **Two issues at once:** a post counts as positive for two issues when the data says so. For example, Sarkar Stress posts that DepSeverity rates moderate or severe count as Depression too, instead of being forced into one.
- **Splits:**
  - The posts in run 6's validation and test splits stay in their splits, so run 6 and the new models are compared on the same posts.
  - New posts are split 80/10/10.
  - Anything matching the current validation and test posts, or the external validation sets, is removed first (as `external_overlap.py` does).
- **Time:** run 6 trained at about 9 posts a second on this laptop. The 8 models should take about 15–20 hours in total, run in the background with `--resume`.
- **New scripts:** `profiling_data_v3.py` (data), `train_issue_model.py --issue <name>` (training), `compare_issue_models.py` (keep rule) and `evaluate_issue_models.py` (results).

## 4. Deciding whether to keep it

As for runs 5 and 6, the keep rule is written and committed before training. The test split and the external sets are scored only after the decision.

Measured on the validation posts, with run 6 and the new models scored the same way:

- **Per-issue F1 (one issue against the rest):** run 6's probability for that type, against the new model for it, with cut-offs chosen the same way for both.
- **Accuracy and macro-F1** over the 8 issues plus Normal, taking the highest chance.
- **Depression severity:** macro-F1 on DepSign / DepSeverity.
- **Safety:**
  - suicidal posts opening a case must not fall below run 6;
  - posts the experts rated Severe opening a case must not fall.
- **False alarms:** Normal posts opening a case.
- **Speed:** time per journal, measured back to back with run 6.

## 5. After a keep decision

- `risk_analyzer.py` loads the 8 models. `labels.json` goes to version 3.0, so stored profiles show which model made them.
- The suicide cut-off is chosen again on the new validation split.
- Tests are updated and all suites must pass.
- Then:
  - the test split, the external validation and the Gaur check;
  - `backfill_profiles.py --redo` only with your yes and a database backup first;
  - the report (method, design, results), with a backup first.

## 6. Downloads needed (your approval)

| File | Source | Size | Licence |
|---|---|---|---|
| depression_pre_features_tfidf_256.csv | Zenodo record 3941387 (Low et al., 2020) | 60.5 MB | ODC-PDDL (public domain) |
| anxiety_pre_features_tfidf_256.csv | same | 56.7 MB | same |
| suicidewatch_pre_features_tfidf_256.csv | same | 56.1 MB | same |
| socialanxiety_pre_features_tfidf_256.csv | same | 34.2 MB | same |
| healthanxiety_pre_features_tfidf_256.csv | same | 11.9 MB | same |
| addiction_2018, alcoholism_2018, schizophrenia_2018, bipolarreddit_2018, ptsd_2018 (5 files) | same | 10.5 MB together | same |
| dreaddit.zip | cs.columbia.edu/~eturcan/data (Turcan & McKeown, 2019) | 1.3 MB | research dataset from the authors |

About 231 MB in all. Each will be saved in its own folder under `dataset/`, with md5 sums recorded.

## 7. Will accuracy and F1 be higher?

Possibly for some issues. It is not guaranteed, and it will only be known once measured.

- **Per-issue F1 will look higher than 75%, but that is not a fair comparison.** "Depression or not" is an easier question than "which of 13", so the new models' F1 will look higher than run 6's 75.35% macro-F1 on its own. Section 4 compares like with like instead.
- **Where gains are most likely: the weak issues, and only through more data.**
  - Run 6's test F1 is weakest for Depression (0.52), Stress (0.53) and Suicidal risk (0.65).
  - These posts overlap, and Sarkar gives each one only one label. Separate models do not fix that by themselves.
  - What may help:
    - about 20,000 more posts each for depression and suicidal risk;
    - letting a post count for two issues.
  - Stress gets little new data: Dreaddit was mostly already in the data (see the correction in Section 1), so stress stays the issue with the fewest posts.
- **Little room where run 6 is already good:** Anxiety (0.83), PTSD (0.83), Substance use (0.86). Some room for Bipolar (0.76) and Schizophrenia (0.76), but little new data for them.
- **Severity:**
  - Depression severity may improve, because that model learns severity from depression posts only.
  - The other issues have no expert severity labels, so their severity stays with their standards, unchanged.
- **Costs:**
  - **Speed:** about 8 times the model work per journal, likely several hundred milliseconds instead of 70–155 ms. The report's 150 ms target for journal analysis (4.2.3) would probably be missed.
  - **Memory:** about 2 GB for the models.
  - **Startup and training:** slower startup, and 15–20 hours of training.
- **A real gain whatever the F1:** a journal can show several issues at once.
- **If the speed is not acceptable:** fall back to one encoder with 8 separate yes/no outputs. That keeps the several-issues-at-once result and runs as fast as now, but the issues share one model.
