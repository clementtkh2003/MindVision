# -*- coding: utf-8 -*-
"""Text of the IEEE article summary. Every figure comes from Documentation/FYP 2.docx (run 13, 14 Dec 2026; safety features and limitations 25 Dec 2026).
Citations are written {key}; build_article.py numbers them in order of first use."""

TITLE = "MindVision: AI-Assisted Psychological Risk Profiling System"

AUTHORS = [
    ["Clement Tan Kai Hsueh", "Faculty of Computing and Informatics", "Universiti Malaysia Sabah", "Kota Kinabalu, Malaysia"],
    ["Ng Giap Weng", "Faculty of Computing and Informatics", "Universiti Malaysia Sabah", "Kota Kinabalu, Malaysia"],
]

ABSTRACT = (
    "Depression among Malaysian adults doubled between 2019 and 2023, while the country has about 1.27 psychiatrists "
    "per 100,000 people. This paper presents MindVision, a web-based decision-support system that helps counselors "
    "reach the clients at greatest risk sooner while keeping their records private. Clients complete the PHQ-9, GAD-7 "
    "and DASS-21 questionnaires and write free-text journals. A DistilBERT model fine-tuned on 20,074 labelled forum "
    "posts estimates, for each journal, the probability of nine types: Normal and eight mental health issues. A journal "
    "opens a triage case only for crisis wording, a warning sign of one of the issues or a suicidal-risk probability "
    "of at least 15%, and a counselor "
    "confirms or changes every level in a second, human phase after consulting the client. Clinical records are "
    "encrypted field by field with "
    "AES-256-GCM, and video consultations use WebRTC with DTLS-SRTP. All 22 functional test suites passed, and a journal "
    "was analysed in 59 to 74 ms on a laptop CPU. On 2,394 held-out posts the model identified the type in 80.45% of "
    "cases (macro-F1 78.64%), meeting its 80% target, and on 17,688 unseen Reddit posts in 75.05%; 90.51% of unseen "
    "suicidal posts opened a triage case. The results support using type probabilities to order a counselor's queue, "
    "not to make a diagnosis."
)

KEYWORDS = ("mental health, risk profiling, DistilBERT, clinical triage, natural language processing, "
            "AES-256-GCM, WebRTC")

# Body: list of (kind, payload). kinds: h1, h2, p, bullets, table, fig_wide, fig_col
BODY = [
    ("h1", "Introduction"),
    ("p", "Malaysia faces a growing need for mental health care. The National Health and Morbidity Survey 2023 found that "
          "depression among adults rose from 2.3% in 2019 to 4.6%, about one million people {IKU}, while the country has "
          "1.27 psychiatrists per 100,000 residents, fewer than one in states such as Pahang, Kedah and Sabah {Ng2018}. "
          "Clinicians spend up to 35% of their working time on documentation {Joukes}, and in the public sector a first "
          "psychotherapy session can be six months to a year away. Most intake queues are ordered by arrival time, so a "
          "client at acute risk may wait behind routine cases."),
    ("p", "Screening questionnaires such as the PHQ-9 {PHQ9} and GAD-7 {GAD7} are short and validated, but they are "
          "completed occasionally and depend on what the client chooses to report. Expressive writing is an established "
          "therapeutic practice {Pennebaker}, journals give a counselor the client's own words between sessions, and "
          "machine learning methods for detecting mental health problems have been reviewed systematically "
          "{AbdRahman}. Existing services use neither well: commercial telehealth platforms such as Talkspace "
          "{Darnell} match clients with therapists but do not order them by risk, consumer chatbots offer self-help "
          "without a clinical "
          "escalation path, and hospital record systems add to the documentation load. Mental health data is also "
          "sensitive personal data under the Personal Data Protection (Amendment) Act 2024 {PDPA}, so such a system "
          "must protect it by design {Wang}."),
    ("p", "MindVision addresses these gaps with a web platform for clients, counselors and administrators. Its three "
          "objectives were: (1) to identify validated assessment tools and language techniques on which to base an "
          "AI risk profiling model; (2) to build a secure multi-portal web system with a Flask backend and a deep "
          "learning profiling engine in TensorFlow; and (3) to evaluate the system's accuracy and performance, with "
          "a target type accuracy of at least 80% on a held-out test set and journal analysis within 150 ms. "
          "Section II reviews related work, Section III describes the design, Section IV reports the results and "
          "Section V discusses their limits."),

    ("h1", "Related Work"),
    ("h2", "Screening Instruments"),
    ("p", "The PHQ-9 scores nine depression symptoms over two weeks {PHQ9} and the GAD-7 seven anxiety symptoms {GAD7}; "
          "both have published severity bands. The DASS-21 gives separate depression, anxiety and stress scores over "
          "one week {DASS}, and the Columbia-Suicide Severity Rating Scale (C-SSRS) grades suicidal ideation and "
          "behaviour {CSSRS}. MindVision keeps the official bands of the three questionnaires and shows each "
          "issue's published standard to counselors as a reference guide."),
    ("h2", "Language Models for Mental Health Text"),
    ("p", "Machine learning methods for mental health detection range from classic classifiers to deep neural "
          "networks {AbdRahman}. Transformer models {Vaswani} such as BERT {Devlin} read every word "
          "in the context of the whole text. DistilBERT keeps 97% of BERT's language understanding with 40% fewer "
          "parameters and runs 60% faster {Sanh}, which matters on a server without a GPU. MentalBERT is pre-trained on "
          "mental health forum text {Ji} but keeps BERT's twelve layers. MindVision fine-tunes DistilBERT, and Section "
          "IV compares the two models' speed."),
    ("h2", "Existing Systems"),
    ("p", "Telehealth platforms connect clients with therapists but leave risk ordering to manual intake {Darnell}. "
          "Chatbots such as Woebot and Wysa support mild distress but are separate from clinical services. Electronic "
          "health records such as Epic and Cerner store notes but do not read them, and perimeter-based security "
          "leaves a central database exposed once an attacker is inside {Wang}. MindVision combines automated "
          "profiling with a human decision and per-field encryption; Table I summarises the differences."),

    ("h1", "System Design and Methodology"),
    ("h2", "Development Approach and Architecture"),
    ("p", "The system was built with Agile Scrum {Scrum} in short sprints, each ending with a working increment and a "
          "review. The backend is a Flask 3.1 application with eleven modules: authentication, clinical assessment, AI "
          "profiling, triage, progress, appointment matching, secure consultation, resource library, feedback, "
          "notifications and system monitoring. It stores its data in twenty-one MySQL tables. Flask-SocketIO carries "
          "chat and the signaling for video calls. Clients self-register with an emailed six-digit code."),
    ("table", {
        "title": "MindVision and Existing Systems",
        "widths": [1050, 1950, 1850],
        "header": ["Aspect", "Existing systems", "MindVision"],
        "rows": [
            ["Screening", "Intake forms (telehealth), scripted dialogue (chatbots), manual entry (EHRs)", "Questionnaires and a journal model"],
            ["Queue order", "By arrival or manual review", "Triage rule, then a counselor"],
            ["Crisis path", "Therapist or clinician review; self-help only in chatbots", "A case and crisis helplines at once"],
            ["Security", "Perimeter defence; encrypted calls", "Per-request checks, per-field encryption, DTLS-SRTP"],
        ],
    }),
    ("h2", "Portals"),
    ("p", "Clients complete PHQ-9, GAD-7 and DASS-21 check-ins and write journals. They see their questionnaire "
          "results as the official bands in plain words, never a triage tier or an AI "
          "score. They can book a session with a recommended counselor, chat and video-call their counselor, rate "
          "completed sessions, change counselor, read a resource library and open a list of helplines at any time. "
          "Counselors see a shared intake queue, "
          "accept cases, and work from a client record that holds contact details, questionnaires, journal profiles, "
          "the triage history, encrypted progress notes and a safety plan; they validate and re-classify cases, answer "
          "session requests, set working hours and leave, and record each session's outcome. Case alerts and session "
          "reminders are also sent by email. Administrators create counselor accounts, suspend accounts, "
          "manage the library and read feedback reports, live system health and a log of who opened each record."),
    ("h2", "Training Data"),
    ("p", "The profiling model was trained on public, labelled posts. Normal, Depression, Anxiety, Stress, Suicidal risk "
          "and Bipolar statements come from Sarkar's dataset {Sarkar}; PTSD, Substance use, Psychosis, further Bipolar "
          "posts and long everyday posts from non-clinical forums come from the Reddit Mental Health Dataset {Low}; and "
          "health-anxiety posts from Patricia's dataset {Patricia}. Where Sarkar's Stress posts were also rated by "
          "experts in DepSeverity {Naseem}, posts rated moderately or severely depressed were trained as Depression. "
          "After cleaning and de-duplication, each type was capped at about 3,000 texts, giving 20,074 training, 2,383 "
          "validation and 2,394 test posts. The same cleaning runs at training and prediction time: it writes "
          "contractions out in full and removes punctuation, for the reason given in Section IV."),
    ("h2", "Profiling Model"),
    ("p", "The model is distilbert-base-uncased (6 layers, 66 million parameters). The output for the [CLS] token passes "
          "through dropout of 0.1, a 768-unit dense layer with ReLU and dropout of 0.2, and then a nine-way output over "
          "Normal and the eight issues: Depression, Anxiety, Stress, Suicidal risk, Substance use, Psychosis, Bipolar and "
          "PTSD. The nine logits z are turned into probabilities with Softmax:"),
    ("eq", "softmax"),
    ("p0", "Training used class-weighted cross-entropy (weights capped at 5), the Adam optimiser with a learning "
          "rate of 3e-5 decaying linearly to zero, batches of 16 and inputs of 256 tokens for three epochs; the epoch "
          "with the best validation macro-F1 (the third) was kept. On the CPU of an Intel Core i5-13500HX laptop, "
          "training took 174 minutes. In use, a long journal is split into windows of 254 tokens that overlap by 32, "
          "up to 40 windows, and the probabilities are averaged (Fig. 1). An earlier run's model adds a depression severity "
          "to depression journals, for reference only."),
    ("fig_wide", ("fig5_10_demographic_context_flow.png",
                  "Profiling engine: the journal's type probabilities, the triage rule and the counselor's view.",
                  "Clients complete PHQ-9, GAD-7 and DASS-21 check-ins",
                  0.92)),   # 19 Dec 2026: the redrawn figure is taller; 92% keeps its old height
    ("h2", "Triage Rule and Two-Phase Triage"),
    ("p", "The probabilities say how much a journal resembles the posts of each type; they are not a diagnosis. A "
          "journal therefore opens a triage case in only three ways. Crisis wording, such as phrases about suicide, "
          "self-harm or harming others, opens a Severe case. Otherwise, a warning sign of one of the issues "
          "(such as \u201crelapsed\u201d) or a Suicidal risk probability of at least 15% opens a Moderate case. The "
          "15% cut-off has the highest F2 score on the validation split,"),
    ("eq", "f2"),
    ("p0", "where P is precision and R recall, so that a missed suicidal post weighs more than a false alarm. At "
          "this cut-off the flag covered 90.3% of the 299 validation Suicidal risk posts and 10.0% of the others. "
          "Every case shows the client crisis helplines, and the counselor sees the nine "
          "probabilities as bars on the client record (Fig. 2). The PHQ-9, GAD-7 and DASS-21 open cases "
          "through their own bands, and any PHQ-9 item 9 answer above zero opens one at once."),
    ("fig_col", ("fig5_2a_client_journal_profile_cropped.png",
                 "Client record seen by the counselor: a depression journal read as 94.64% Depression; it opens no "
                 "case because it has no crisis wording or warning sign and a low Suicidal risk probability.")),
    ("p", "A case starts in Phase 1, routed to the client's counselor or to a shared intake queue (Fig. 3). A counselor "
          "accepts it with a single database update that succeeds only while nobody owns the case. In Phase 2 the "
          "counselor validates the case only after consulting the client: a chat in which both have written, a "
          "video call both joined, or a booked session marked Completed, after the case was last assigned or "
          "changed; until then the server refuses the validation (HTTP 409). The counselor then confirms the type "
          "of issue, notes what the consultation showed, writes encrypted clinical notes and sets the level to Mild, "
          "Moderate or Severe. "
          "Automated results can only raise a client's level; only a counselor lowers it, with a written reason. "
          "A client who changes counselor sends a new case back to the shared queue. Every step is logged in a "
          "triage history shown on the client record."),
    ("h2", "Model Selection"),
    ("p", "The model was trained thirteen times. Each of the later runs was judged by a rule written and saved with "
          "checksums before it was trained, on the validation posts only, with 95% confidence "
          "intervals from a paired bootstrap of 2,000 resamples; the test set was scored once, after the rule was "
          "met. The deployed thirteenth run had to be clearly more accurate than the sixth, no worse in macro-F1, in "
          "any type's F1 or in the Suicidal risk AUC, and at least 80% accurate on validation. It met all six "
          "conditions, one of them only after rounding (validation accuracy 77.17% for the sixth run, 81.54% for the "
          "thirteenth)."),
    ("fig_wide", ("fig5_3_two_phase_triage.png",
                  "Two-phase triage: automated Phase 1 intake and routing, acceptance by one counselor, the "
                  "counselor's Phase 2 validation after a consultation, and a change of counselor.",
                  "The probabilities say how much a journal resembles")),
    ("h2", "Security"),
    ("p", "Journals, chat messages, triage and progress notes are encrypted per field with AES-256-GCM, using a random "
          "96-bit nonce and a 128-bit authentication tag {GCM}. Passwords and emailed codes are stored as PBKDF2-SHA256 "
          "hashes. Every signed-in request re-checks the account status and a token version, so suspending an account "
          "or resetting its password ends all its sessions. A counselor can open a client's chat and progress notes only "
          "after accepting the case or agreeing a session. All queries are parameterised, and video calls run peer to "
          "peer over WebRTC, whose "
          "media is encrypted with DTLS-SRTP {RFC8827}."),

    ("h1", "Results"),
    ("h2", "Functional Testing and Latency"),
    ("p", "All 22 functional test suites passed. They cover sign-in and session revocation, email verification and "
          "password reset, the PHQ-9 item 9 check, the journal profile and triage rule, two-phase triage and its "
          "history, caseload access, encrypted storage, booking under concurrent requests, the DASS-21, the client "
          "safety features and WebRTC calls. Table II gives the latency of each layer, measured on the development "
          "laptop. Analysing a journal "
          "took 59 to 74 ms on the CPU, well within the 150 ms target (123 to 170 ms with a depression severity). "
          "MentalBERT, timed on another day with the same "
          "setup, averaged 354.55 ms against 66.99 ms for the profiling model, so DistilBERT was about 5.3 times faster."),
    ("table", {
        "title": "Latency of Each Layer",
        "widths": [2800, 1000, 1000],
        "header": ["Layer and measure", "Mean (ms)", "P95 (ms)"],
        "rows": [
            ["Database ping (50 queries)", "0.076", "0.111"],
            ["Indexed SELECT (50 queries)", "0.468", "0.445"],
            ["AES-256-GCM encrypt (100 runs)", "0.003", "0.002"],
            ["AES-256-GCM decrypt (100 runs)", "0.002", "0.002"],
            ["Journal analysis, 4 words (50 runs)", "59.44", "60.93"],
            ["Journal analysis, 16 words (50 runs)", "65.43", "67.14"],
            ["Journal analysis, 42 words (50 runs)", "74.39", "77.16"],
            ["REST route dispatch (50 requests)", "1.24", "2.91"],
            ["WebRTC signaling (10 calls)", "19.6", "22.0 (max)"],
            ["WebRTC call set-up (10 calls)", "25.3", "27.1 (max)"],
        ],
    }),
    ("h2", "Type Classification on the Held-Out Test Set"),
    ("p", "Read the way the app reads a journal, the thirteenth run identified the type of 80.45% of the 2,394 test "
          "posts (macro-F1 78.64%), meeting the 80% target, and the true type was one of its two most likely types for "
          "90.94% of posts (Table III). Substance use, Normal and PTSD were recognised best, and Depression, Stress and "
          "Suicidal risk least well. The most common mix-ups were Depression read as Suicidal risk (72 posts) and "
          "Suicidal risk read as Depression (48 posts), types whose posts share many symptoms. The margin is small: "
          "read from only its first 256 tokens, as in the rule set before training, the model reached 79.66%, 9 posts "
          "short of 80%. Table IV compares it with the sixth run, which it replaced."),
    ("table", {
        "title": "Results per Type on the Held-Out Test Set",
        "widths": [1500, 900, 800, 800, 800],
        "header": ["Type", "Precision", "Recall", "F1", "Posts"],
        "rows": [
            ["Normal", "91.41%", "89.22%", "90.30%", "334"],
            ["Depression", "60.64%", "60.16%", "60.40%", "251"],
            ["Anxiety", "82.88%", "86.59%", "84.69%", "246"],
            ["Stress", "57.01%", "64.89%", "60.70%", "94"],
            ["Suicidal risk", "67.89%", "74.25%", "70.93%", "299"],
            ["Substance use", "90.49%", "92.00%", "91.24%", "300"],
            ["Psychosis", "83.85%", "81.33%", "82.57%", "300"],
            ["Bipolar", "83.87%", "77.04%", "80.31%", "270"],
            ["PTSD", "89.08%", "84.33%", "86.64%", "300"],
            ["Macro average", "78.57%", "78.87%", "78.64%", "2,394"],
        ],
    }),
    ("table", {
        "title": "Sixth and Thirteenth (Deployed) Runs",
        "widths": [2800, 1000, 1000],
        "header": ["Measure", "Run 6", "Run 13"],
        "rows": [
            ["Validation accuracy (2,383 posts)", "77.17%", "81.54%"],
            ["Test accuracy, whole journal (2,394)", "76.52%", "80.45%"],
            ["Test macro-F1, whole journal", "74.81%", "78.64%"],
            ["Test accuracy, first 128 / 256 tokens", "77.57%", "79.66%"],
            ["True type among top two (test)", "88.26%", "90.94%"],
            ["Unseen multi-class accuracy (17,688)", "71.27%", "75.05%"],
            ["Unseen suicidal posts, crisis or flag case", "89.57%", "89.17%"],
        ],
    }),
    ("h2", "Unseen Reddit Posts"),
    ("p", "Two test sets collected separately from the training data were used {Hasan}, after removing posts that "
          "matched training texts. On 17,688 multi-class posts in six classes the model read 75.05% as their labelled "
          "type (macro-F1 79.03%), against 71.27% for the sixth run, the first gain on the held-out test set that "
          "carried over to these posts (Table V). Schizophrenia, bipolar and complex PTSD posts were read best; "
          "control posts were often read as Stress and depression posts as Suicidal risk, the same confusions as on "
          "the held-out set. On 7,555 suicidality posts (Table VI), 90.51% of the suicidal posts opened a triage case "
          "and 25.00% of the others. The Suicidal risk probability alone separated the two groups with an AUC of "
          "0.934 (95% confidence interval 0.929 to 0.939)."),
    ("table", {
        "title": "Unseen Multi-Class Reddit Posts",
        "widths": [1500, 720, 860, 1720],
        "header": ["Class (expected type)", "Posts", "Read as expected", "Most common other"],
        "rows": [
            ["Control (Normal)", "2,998", "58.07%", "Stress 20.1%"],
            ["Anxiety", "2,983", "69.26%", "Depression 7.7%"],
            ["Bipolar", "2,996", "90.39%", "Depression 3.0%"],
            ["Depression", "2,951", "55.03%", "Suicidal risk 17.8%"],
            ["Complex PTSD (PTSD)", "2,992", "84.73%", "Depression 4.3%"],
            ["Schizophrenia (Psychosis)", "2,768", "93.97%", "Bipolar 3.1%"],
            ["All posts", "17,688", "75.05%", "Macro-F1 79.03%"],
        ],
    }),
    ("table", {
        "title": "Unseen Suicidality Posts (3,711 Suicidal, 3,844 Not)",
        "widths": [2600, 1100, 1100],
        "header": ["Rule or output", "Suicidal found", "Others flagged"],
        "rows": [
            ["Crisis wording (with danger wording)", "56.32%", "7.70%"],
            ["Most likely type is Suicidal risk", "70.06%", "4.73%"],
            ["Suicidal risk of 15% or more", "85.39%", "12.51%"],
            ["Triage case (deployed rule)", "90.51%", "25.00%"],
        ],
    }),
    ("h2", "Shortcut Checks and Security Tests"),
    ("p", "Each run was also scored on test posts restyled without changing their meaning. The first run had learned "
          "that an apostrophe means “not depression”: with contractions put back, its Suicidal risk recall "
          "fell from 78.9% to 12.4%, because the Depression and Suicidal risk training posts had their contractions "
          "written out. The second run relied on punctuation in the same way. Since the cleaning was changed, 0.0% of "
          "the deployed model's predictions change under either restyling. In the security tests, the database held "
          "only ciphertext for journals, chat messages and notes; altering one byte of a stored note made decryption fail its "
          "tag check; SQL injection and script payloads had no effect; and suspended accounts, other counselors' "
          "requests and clashing bookings were refused with HTTP 401, 403 and 409."),

    ("h1", "Discussion"),
    ("p", "The model is good at recognising the broad area a journal is about, but its labels come from forums, and "
          "neighbouring types such as depression and suicidal risk, or anxiety and stress, are often confused. On the "
          "test set 31.83% of posts had two or more types at 15% or more, most often Depression with Suicidal risk. "
          "MindVision therefore shows the counselor every probability, opens a case only for crisis wording, a "
          "warning sign or the suicide review flag, and leaves the level to the counselor. An earlier engine that also "
          "graded severity from "
          "the text opened cases for 93.56% of the unseen suicidal posts and 29.01% of the others; the deployed rule "
          "opens fewer, each with a reason the counselor can check."),
    ("p", "The work has limits. The type labels show agreement with forums, not a clinician's judgement, and the test "
          "posts are Reddit posts, not journals from a counseling service. Only depression journals show a severity, "
          "and a journal that describes severe depression in words outside the fixed warning signs opens no case "
          "unless a questionnaire does: only 57.00% of the unseen "
          "depression posts opened one. The system reads plain English: ten short journals about suicide all opened a "
          "case in plain English, but only six did in internet slang, one in mixed Malay and English, and none in "
          "Malay or Chinese. All timings come from one laptop with both video peers on the same machine. No real "
          "counselors or clients have used the system, and only the sign-up code has been sent through a live email provider, because a "
          "trial first needs ethics approval and then regular reports."),

    ("h1", "Conclusion and Future Work"),
    ("p", "MindVision delivers a working web platform with eleven modules, a profiling engine that estimates nine type "
          "probabilities for a journal in 59 to 74 ms on a CPU, and a two-phase triage process in which automated "
          "results order the queue and a counselor makes the decision. All three objectives were met: the model read "
          "80.45% of held-out posts correctly, 75.05% of unseen Reddit posts, and 90.51% of unseen suicidal posts "
          "opened a triage case, while database and encryption costs stayed below a millisecond. Future work should "
          "add Malay and Malaysian English text, use counselors' Phase 2 decisions as labels from real use, label "
          "posts with every problem they show so that co-occurring problems can be named, and run a pilot study in a "
          "university counseling service before any clinical use."),
]

ACK = ("The first author thanks Assoc. Prof. Dr. Ng Giap Weng for supervising this project, and the Faculty of "
       "Computing and Informatics, Universiti Malaysia Sabah, for its support.")

REFS = {
    "IKU": "Institute for Public Health, “National Health and Morbidity Survey (NHMS) 2023: Non-communicable diseases "
           "and healthcare demand, technical report,” National Institutes of Health, Ministry of Health Malaysia, "
           "Shah Alam, Malaysia, 2024.",
    "Ng2018": "C. G. Ng, C. L. Toh, B. Francis, and S. Y. Tan, “Psychiatrists in Malaysia: The ratio and "
              "distribution,” *Malaysian J. Psychiatry*, vol. 27, no. 1, 2018.",
    "Joukes": "E. Joukes, A. Abu-Hanna, R. Cornet, and N. F. de Keizer, “Time spent on dedicated patient care and "
              "documentation tasks before and after the introduction of a structured and standardized electronic "
              "health record,” *Appl. Clin. Inform.*, vol. 9, no. 1, pp. 46–53, 2018.",
    "PHQ9": "K. Kroenke, R. L. Spitzer, and J. B. W. Williams, “The PHQ-9: Validity of a brief depression severity "
            "measure,” *J. Gen. Intern. Med.*, vol. 16, no. 9, pp. 606–613, 2001.",
    "GAD7": "R. L. Spitzer, K. Kroenke, J. B. W. Williams, and B. Löwe, “A brief measure for assessing "
            "generalized anxiety disorder: The GAD-7,” *Arch. Intern. Med.*, vol. 166, no. 10, pp. 1092–1097, "
            "2006.",
    "Pennebaker": "J. W. Pennebaker, “Writing about emotional experiences as a therapeutic process,” *Psychol. "
                  "Sci.*, vol. 8, no. 3, pp. 162–166, 1997.",
    "AbdRahman": "R. Abd Rahman, K. Omar, S. A. Mohd Noah, M. S. N. Mohd Danuri, and M. A. Al-Garadi, “Application "
                 "of machine learning methods in mental health detection: A systematic review,” *IEEE Access*, "
                 "vol. 8, pp. 183952–183964, 2020.",
    "Darnell": "D. Darnell, M. D. Pullmann, T. D. Hull, S. Chen, and P. Areán, “Predictors of disengagement and "
               "symptom improvement among adults with depression enrolled in Talkspace, a technology-mediated "
               "psychotherapy platform: Naturalistic observational study,” *JMIR Form. Res.*, vol. 6, no. 6, "
               "Art. no. e36521, 2022.",
    "PDPA": "Personal Data Protection (Amendment) Act 2024 (Act A1727), Laws of Malaysia, Attorney General’s "
            "Chambers of Malaysia, Putrajaya, 2024.",
    "Wang": "Z. Wang, X. Yu, P. Xue, Y. Qu, and L. Ju, “Research on medical security system based on zero "
            "trust,” *Sensors*, vol. 23, no. 7, Art. no. 3774, 2023.",
    "DASS": "S. H. Lovibond and P. F. Lovibond, *Manual for the Depression Anxiety Stress Scales*, 2nd ed. Sydney, "
            "Australia: Psychology Foundation, 1995.",
    "CSSRS": "K. Posner et al., “The Columbia–Suicide Severity Rating Scale: Initial validity and internal "
             "consistency findings from three multisite studies with adolescents and adults,” *Am. J. Psychiatry*, "
             "vol. 168, no. 12, pp. 1266–1277, 2011.",
    "Vaswani": "A. Vaswani et al., “Attention is all you need,” in *Proc. Adv. Neural Inf. Process. Syst.*, "
               "vol. 30, 2017, pp. 5998–6008.",
    "Devlin": "J. Devlin, M.-W. Chang, K. Lee, and K. Toutanova, “BERT: Pre-training of deep bidirectional "
              "transformers for language understanding,” in *Proc. NAACL-HLT*, 2019, pp. 4171–4186.",
    "Sanh": "V. Sanh, L. Debut, J. Chaumond, and T. Wolf, “DistilBERT, a distilled version of BERT: Smaller, "
            "faster, cheaper and lighter,” arXiv:1910.01108, 2019.",
    "Ji": "S. Ji, T. Zhang, L. Ansari, J. Fu, P. Tiwari, and E. Cambria, “MentalBERT: Publicly available "
          "pretrained language models for mental healthcare,” in *Proc. 13th Lang. Resour. Eval. Conf. (LREC)*, "
          "2022, pp. 7184–7190.",
    "Scrum": "K. Schwaber and J. Sutherland, *The Scrum Guide*. Scrum.org and Scrum Inc., 2020.",
    "Sarkar": "S. Sarkar, “Sentiment analysis for mental health,” Kaggle dataset, 2024. [Online]. Available: "
              "https://www.kaggle.com/datasets/suchintikasarkar/sentiment-analysis-for-mental-health",
    "Low": "D. M. Low, L. Rumker, J. Torous, G. Cecchi, S. S. Ghosh, and T. Talkar, “Natural language processing "
           "reveals vulnerable mental health support groups and heightened health anxiety on Reddit during COVID-19: "
           "Observational study,” *J. Med. Internet Res.*, vol. 22, no. 10, Art. no. e22635, 2020.",
    "Patricia": "M. V. Patricia, “Mental health data (anxiety),” Kaggle dataset, 2024. [Online]. Available: "
                "https://www.kaggle.com/datasets/michellevp/predicting-anxiety-in-mental-health-data",
    "Naseem": "U. Naseem, A. G. Dunn, J. Kim, and M. Khushi, “Early identification of depression severity levels "
              "on Reddit using ordinal classification,” in *Proc. ACM Web Conf.*, 2022, pp. 2563–2572.",
    "GCM": "M. J. Dworkin, “Recommendation for block cipher modes of operation: Galois/Counter Mode (GCM) and "
           "GMAC,” NIST, Gaithersburg, MD, USA, Special Publication 800-38D, 2007.",
    "RFC8827": "E. Rescorla, “WebRTC security architecture,” IETF, RFC 8827, 2021.",
    "Hasan": "K. Hasan and J. Saquer, “A benchmark suite of Reddit-derived datasets for mental health "
             "detection,” Zenodo dataset, 2025, doi: 10.5281/zenodo.17114739.",
}
