"""The report's Chapter 5/6 flow diagrams, written from the current code (3 Dec 2026; Figures 5.6 to 5.10 redrawn
on 14 Dec 2026 for the types-only engine, 5.8 and 5.9 added here; 5.3 redrawn on 17 Dec 2026 with the journal triage
rule and the change of counselor; 5.10 on 19 Dec 2026 with run 6's depression severity, display only, and on 20 Dec 2026 with its background reading; 5.1, 5.2, 5.3 and 6.1
reworded on 25 Dec 2026: safety plans, email alerts, counselors on leave, observations instead of vital signs), and
Figure 4.16, the system architecture (29 Dec 2026).
Run: webapp/venv/Scripts/python.exe -I Documentation/diagrams/src/figures.py  then  render.ps1"""
import sys
sys.path.insert(0, __import__('os').path.dirname(__file__))
from figgen import arrow, box, build, note

FIGS = []

# ---------------- Figure 4.16: system architecture (app.py, modules/, backend/, schema.sql) ----------------
FIGS.append(build('fig4_16_system_architecture', 608, [
    box(10, 32, 250, 92, 'Client pages', ['journal, questionnaires, booking,', 'chat, video, safety plan'], 'green', 13),
    box(334, 32, 250, 92, 'Counselor pages', ['triage queue, client record,', 'schedule, chat, video'], 'green', 13),
    box(658, 32, 250, 92, 'Administrator pages', ['accounts, system health,', 'record access'], 'green', 13),
    box(10, 200, 898, 76, 'Flask 3.1 server (Python 3.10): request checks', ['signed session cookie, account status re-checked on every request, access by role and by client, input checks'], 'grey', 13),
    box(10, 312, 250, 132, 'AI profiling engine', ['DistilBERT: nine type', 'probabilities; crisis and warning', 'wording rules; loaded once,', 'runs inside the server'], 'yellow', 13),
    box(294, 312, 330, 132, 'Eleven functional modules', ['authentication, assessment, AI profiling, triage,', 'progress, appointment, consultation, library,', 'feedback, notification, system incident', '(one Flask blueprint each)'], 'lavender', 13),
    box(658, 312, 250, 132, 'Shared services', ['AES-256-GCM encryption,', 'connection pool (20), email alerts', 'and session reminders'], 'lavender', 13),
    box(10, 500, 250, 98, 'Model files on disk', ['encoder and output layer weights;', 'read once at server start'], 'blue', 13),
    box(294, 500, 614, 98, 'Database: MariaDB 10.4 (MySQL-compatible)', ['21 tables; journals, chat messages and clinical notes are stored encrypted;', 'the encryption key is kept outside the database'], 'blue', 13),
], [
    arrow(150, 124, 150, 198), arrow(459, 124, 459, 198), arrow(783, 124, 783, 198),
    arrow(260, 78, 332, 78), arrow(334, 78, 262, 78),
    arrow(459, 276, 459, 310), arrow(294, 378, 262, 378), arrow(624, 378, 656, 378),
    arrow(150, 500, 150, 446), arrow(783, 444, 783, 498),
], [
    note(10, 8, 640, 'Presentation layer: the web browser (Jinja2 pages, HTML, CSS, JavaScript, Chart.js)', 13, bold=True),
    note(262, 84, 70, 'video,\npeer to peer', 11.5, 'center'),
    note(162, 140, 290, 'HTTP: pages and JSON; Socket.IO: live\nchat and video call signaling', 12),
    note(10, 178, 125, 'Application layer', 13, bold=True),
    note(10, 476, 125, 'Data layer', 13, bold=True),
]))

# ---------------- Figure 5.1: field-level encryption (backend/crypto_service.py) ----------------
FIGS.append(build('fig5_1_crypto_engine', 500, [
    box(10, 30, 215, 105, 'Clinical text', ['journal, chat message, triage', 'or progress note, safety plan,', 'type profile (JSON)'], 'grey'),
    box(262, 30, 300, 105, 'AES-256-GCM encrypt', ['new random 12-byte nonce for every', 'value (os.urandom); 16-byte tag;', 'if it fails, the save is stopped'], 'lavender'),
    box(600, 30, 308, 105, 'Stored in MySQL', ['ENC::GCM::v1:: +', 'base64(nonce + ciphertext + tag);', 'no plaintext on disk'], 'green'),
    box(262, 160, 300, 90, 'Key', ['MINDVISION_AES_KEY (required in', 'production) or the local dev key file;', 'SHA-256 of it = the 32-byte AES key'], 'yellow'),
    box(600, 275, 308, 105, 'Read from MySQL', ['prefix found: split into the 12-byte', 'nonce and ciphertext + tag;', 'no prefix: older plain text, returned as is'], 'grey', flow=False),
    box(262, 275, 300, 105, 'AES-256-GCM decrypt', ['checks the tag first: any changed', 'bit or a wrong key makes', 'decryption fail'], 'lavender'),
    box(10, 275, 215, 90, 'Tag valid', ['text shown to the', 'authorised user only'], 'green'),
    box(10, 385, 215, 105, 'Tag invalid', ['placeholder text shown:', '"[Confidential Encrypted', 'Content - Decryption Failed]";', 'error logged'], 'red', 12.5, flow=False),
], [
    arrow(225, 82, 260, 82), arrow(562, 82, 598, 82),
    arrow(412, 160, 412, 137, 'key', 430, 152), arrow(412, 250, 412, 273),
    arrow(860, 135, 860, 273), arrow(600, 327, 564, 327), arrow(262, 320, 227, 320),
    arrow(262, 352, 227, 437, via=[(245, 352), (245, 437)]),
], [
    note(10, 6, 300, 'Saving a record (encrypt_text)', 13, bold=True),
    note(600, 252, 300, 'Reading a record (decrypt_text)', 13, bold=True),
    note(262, 398, 646, 'Encrypted: journals, chat messages, triage, consultation and progress notes, triage history notes, confirmed '
         'types, safety plans and the journal type profile. Only the client and the staff allowed to see the record '
         'get the decrypted text.', 12.5),
]))

# ---------------- Figure 5.2: PHQ-9 safety path (modules/assessment_module.py) ----------------
FIGS.append(build('fig5_2_api_safety_interceptor', 330, [
    box(10, 10, 195, 120, 'Client submits PHQ-9', ['9 answers, each 0-3;', 'own record only', '(otherwise 403 / 400)'], 'grey'),
    box(235, 10, 225, 120, 'Score and band', ['total 0-27: 0-4 minimal, 5-9 mild,', '10-14 moderate, 15-19 moderately', 'severe (tier Moderate), 20-27 severe'], 'lavender'),
    box(490, 10, 190, 120, 'Item 9 > 0?', ['(better off dead or', 'hurting yourself)', 'yes: tier Severe', 'no: tier from the total'], 'yellow', flow=False),
    box(710, 10, 198, 120, 'Saved', ['ClinicalAssessment and', 'AIRiskProfile; the client\'s level', 'is only ever raised here', '(a counselor lowers it)'], 'lavender'),
    box(640, 180, 268, 140, 'Moderate, Severe or item 9: case', ['Phase 1 case opened, or its priority', 'raised; status Pending Validation;', "routed to the client's counselor,", 'else the shared intake queue;', 'logged in the triage history'], 'lavender'),
    box(340, 180, 270, 140, 'Counselor alert', ['in the app, level and score only,', 'e.g. "Critical Triage Alert', '(Severe PHQ-9 Result)"; also by', 'email, with the level only'], 'green'),
    box(10, 180, 300, 140, 'Reply to the client', ['band in plain words (no tier, no score);', 'Severe or item 9 > 0: crisis dialog', 'with 999 (emergency), Befrienders KL', '03-7627 2929 and Talian HEAL 15555'], 'red'),
], [
    arrow(205, 70, 233, 70), arrow(460, 70, 488, 70), arrow(680, 70, 708, 70),
    arrow(809, 130, 809, 178), arrow(640, 250, 612, 250), arrow(340, 250, 312, 250),
]))

# ---------------- Figure 5.3: two-phase triage (modules/triage_module.py, assessment_module.py) ----------------
FIGS.append(build('fig5_3_two_phase_triage', 372, [
    box(10, 10, 205, 170, 'Phase 1: automated', ['journal: crisis wording (Severe);', "a type's warning sign or Suicidal", 'risk 15% or more (Moderate);', 'PHQ-9, GAD-7, DASS-21 rated', 'Moderate or Severe; item 9 > 0.', 'Case: Pending Validation'], 'lavender', 12.5),
    box(240, 10, 200, 170, 'Routing', ["the client's counselor, else the", 'last counselor who took the', 'case (active, not on leave, not', 'left by a change of counselor),', 'else the shared intake queue'], 'grey', 12.5),
    box(465, 10, 205, 170, 'Accept case', ['one UPDATE that succeeds only', 'while nobody owns the case;', 'a second counselor gets 409;', 'creates no appointment'], 'lavender', 12.5),
    box(695, 10, 213, 170, 'Phase 2 validation', ['only after a consultation: chat', 'both wrote in, video call both', 'joined or Completed session;', 'confirms the type and Mild,', 'Moderate or Severe; observations', 'and notes encrypted -> Validated'], 'green', 12.5),
    box(10, 222, 205, 140, 'Triage history', ['every step is logged: who', 'acted, the level before and', 'after, notes (encrypted);', 'a timeline on the client record'], 'grey', 12.5),
    box(240, 222, 200, 140, 'Change counselor', ["client's choice: open cases", 'become Transferred, unstarted', 'sessions are cancelled; a new', 'unowned Phase 1 case goes', 'to the shared queue'], 'yellow', 12.5),
    box(465, 222, 205, 140, 'Re-classify', ['validated cases only; Mild,', 'Moderate or Severe with a', 'reason; automated results', 'only raise a level, only a', 'counselor lowers it'], 'lavender', 12.5),
    box(695, 222, 213, 140, 'Archive', ['assigned counselor or admin;', 'a Severe case must be', 'validated first; ends the', 'case-based access'], 'red', 12.5),
], [
    arrow(215, 95, 238, 95), arrow(440, 95, 463, 95), arrow(670, 95, 693, 95),
    arrow(801, 180, 801, 220), arrow(760, 180, 567, 220, via=[(760, 200), (567, 200)]),
    arrow(340, 222, 340, 182, 'new case', 376, 206),
]))

# ---------------- Figure 5.4: WebRTC call (templates/video_consult.html, modules/chat_module.py) ----------------
FIGS.append(build('fig5_4_webrtc_telehealth', 410, [
    box(10, 55, 225, 110, "Client's browser", ['video_consult.html: camera and', 'microphone, RTCPeerConnection'], 'green', 13),
    box(325, 10, 268, 165, 'Flask-SocketIO signalling', ['one room per client-counselor pair;', 'rtc_join, rtc_offer, rtc_answer,', 'rtc_ice_candidate, rtc_leave;', 'relays only; client and assigned', 'counselor only (admins refused);', 'first arrival triggers incoming_call'], 'lavender', 13, flow=False),
    box(683, 55, 225, 110, "Counselor's browser", ['video_consult.html: camera and', 'microphone, RTCPeerConnection'], 'green', 13),
    box(325, 205, 268, 80, 'STUN (Google)', ['public address for each peer;', 'optional TURN relay (MV_TURN_URL)'], 'blue', 13, flow=False),
    box(10, 320, 898, 80, 'Media: peer to peer', ['audio and video go directly between the two browsers, encrypted with DTLS-SRTP;',
                                                'measured: SDP exchange 19.6 ms, call set-up 25.3 ms (loopback, 10 sessions)'], 'green', flow=False),
], [
    arrow(235, 95, 323, 95, 'offer, ICE', 279, 88), arrow(325, 130, 237, 130, 'answer, ICE', 281, 123),
    arrow(593, 95, 681, 95, 'offer, ICE', 637, 88), arrow(683, 130, 595, 130, 'answer, ICE', 639, 123),
    arrow(135, 165, 323, 245, via=[(135, 245)]), arrow(783, 165, 595, 245, via=[(783, 245)]),
    arrow(60, 165, 60, 318), arrow(858, 165, 858, 318),
]))

# ---------------- Figure 5.5: health monitoring (modules/common.py, system_incident_module.py) ----------------
FIGS.append(build('fig5_5_telemetry_monitoring', 320, [
    box(10, 10, 200, 140, 'Probe triggers', ['System health page (every', '30 s while it is visible) and', 'POST /api/admin/probe_live', '(admin only)'], 'grey', 13),
    box(235, 10, 235, 140, 'Live probe', ['database: SELECT 1 (latency);', 'AI engine: one test journal', 'analysed (latency); API: mean of', 'recent request times;', 'Operational or Degraded'], 'lavender', 13),
    box(495, 10, 180, 140, 'SystemHealthLog', ['every probe stored with', 'its three latencies', 'and status'], 'lavender', 13),
    box(700, 10, 208, 140, 'System health page', ['live status, 30-day probe', 'success, today\'s hourly uptime', 'and latency charts, server', 'uptime'], 'green', 13),
    box(495, 195, 413, 115, 'Incidents (admin)', ['add, edit and delete incidents; severity Low, Medium, High', 'or Critical; status Investigating, Monitoring, Mitigated', 'or Resolved. Admin account status changes are logged in', 'the same table as audit entries, kept out of this list.'], 'yellow', 13),
], [
    arrow(210, 80, 233, 80), arrow(470, 80, 493, 80), arrow(675, 80, 698, 80), arrow(804, 195, 804, 152),
]))

# ---------------- Figure 5.6: training data of the deployed model (profiling_data.py, build_type_data.py, summary.json) ----------------
FIGS.append(build('fig5_6_dataset_pipeline', 450, [
    box(10, 30, 290, 72, 'Sarkar (2024)', ['Normal, Depression, Anxiety, Stress,', 'Suicidal (as Suicidal risk), Bipolar'], 'lavender', 13),
    box(10, 110, 290, 98, 'Low et al. (2020), 9 forum files', ['PTSD, substance use (addiction,', 'alcoholism), psychosis, extra bipolar;', 'non-clinical forums as Normal'], 'lavender', 13),
    box(10, 216, 290, 62, 'Patricia (2024)', ['Health-anxiety posts as Anxiety'], 'lavender', 13),
    box(10, 286, 290, 98, 'DepSeverity (Naseem et al., 2022)', ['no posts of its own; its ratings', 'decide the label of the Sarkar', 'posts the two datasets share'], 'blue', 13),
    box(340, 30, 265, 140, 'Cleaning', ['HTML entities, links and forum names', 'removed; contractions written out,', 'punctuation removed (same code as', 'the app); texts under 5 words dropped;', 'duplicates and conflicting labels removed'], 'grey', 12.5),
    box(340, 195, 265, 225, 'Labels', ['9 types: Normal + 8 issues, up to', 'about 2,400 posts each (Stress', '1,247, Anxiety 1,973 in training);', 'Sarkar Stress / Normal posts that', 'DepSeverity rates moderate or', 'severe are trained as Depression', '(462); mild ones are left out;', 'no severity labels (removed', '13 Dec 2026)'], 'grey', 12.5, flow=False),
    box(645, 30, 263, 160, 'Stratified split', ['80% / 10% / 10% by label', '(seed 42); each post stays in', 'the split it had in the earlier', 'runs; no text in both training', 'and evaluation'], 'lavender', 13),
    box(645, 230, 263, 160, 'Final data', ['Training: 20,074 posts', 'Validation: 2,383 posts', 'Test: 2,394 posts', 'Each post has one', 'type label'], 'green', 13.5, flow=False),
], [
    arrow(300, 66, 338, 80), arrow(300, 158, 338, 130), arrow(300, 247, 338, 150),
    arrow(300, 335, 338, 300),
    arrow(472, 170, 472, 193), arrow(605, 307, 643, 150), arrow(776, 190, 776, 228),
], [note(10, 6, 520, 'Sources (build_type_data.py keeps the type rows of profiling_data.py)', 13, bold=True)]))

# ---------------- Figure 5.7: text to model input (backend/text_cleaning.py, risk_analyzer.py, train_profiling_model.py) ----------------
FIGS.append(build('fig5_7_tokenization_tensor_pipeline', 330, [
    box(10, 10, 190, 125, 'Journal text', ['as the client wrote it;', 'the crisis check', 'reads this raw text'], 'grey', 13),
    box(225, 10, 230, 125, 'Cleaning', ['links and forum names removed,', 'quotes straightened, contractions', 'written out, punctuation removed;', 'same code for training and app'], 'lavender', 13),
    box(480, 10, 210, 125, 'WordPiece tokenizer', ['distilbert-base-uncased:', 'lower case, 30,522-word', 'vocabulary; unknown words', 'split into pieces (##)'], 'lavender', 13),
    box(715, 10, 193, 125, 'Windows (app)', ['[CLS] + 254 tokens + [SEP];', 'next window starts 222', 'tokens later (32 shared);', 'up to 40 windows'], 'yellow', 13),
    box(10, 190, 280, 130, 'Training input', ['first 256 tokens (truncated, padded);', 'input_ids + attention_mask;', 'batches of 16, reshuffled each epoch;', '3 epochs, Adam 3e-5 to 0'], 'blue', 13),
    box(330, 190, 270, 130, 'DistilBERT + type head', ['9 type probabilities', 'for each input', '(Figure 5.8)'], 'lavender', 13),
    box(640, 190, 268, 130, 'Journal result', ['type probabilities averaged', 'over all windows'], 'green', 13),
], [
    arrow(200, 72, 223, 72), arrow(455, 72, 478, 72), arrow(690, 72, 713, 72),
    arrow(585, 135, 150, 188, 'training', 360, 146, via=[(585, 152), (150, 152)]),
    arrow(811, 135, 465, 188, 'app', 640, 162, via=[(811, 168), (465, 168)]),
    arrow(290, 255, 328, 255), arrow(600, 255, 638, 255),
]))

# ---------------- Figure 5.8: the model (train_profiling_model.py --heads type, risk_analyzer.py) ----------------
FIGS.append(build('fig5_8_transformer_architecture', 450, [
    box(10, 10, 190, 110, 'Journal text', ['cleaned with the same', 'rules as training'], 'grey', 13),
    box(225, 10, 210, 110, 'WordPiece tokens', ['split into 256-token', 'windows (32 shared)'], 'grey', 13),
    box(460, 10, 230, 140, 'DistilBERT encoder', ['6 Transformer layers', '12 attention heads', '768 hidden units', '66M parameters'], 'lavender', 13, flow=False),
    box(715, 10, 193, 110, '[CLS] vector', ['h (768) per window'], 'lavender', 13),
    box(600, 175, 308, 100, 'Shared layer', ['Dropout 0.1, Dense 768 + ReLU,', 'Dropout 0.2'], 'lavender', 13),
    box(200, 305, 520, 135, 'Type head: Dense 9 + Softmax', ['Normal, Depression, Anxiety, Stress, Suicidal risk,', 'Substance use, Psychosis, Bipolar, PTSD;', 'averaged over all windows of the journal'], 'yellow', 13.5, flow=False),
], [
    arrow(200, 65, 223, 65), arrow(435, 65, 458, 65), arrow(690, 65, 713, 65),
    arrow(811, 120, 811, 173), arrow(700, 275, 600, 303),
], [note(10, 190, 560, 'Loss: class-weighted cross-entropy over the 9 types.', 12.5),
    note(10, 212, 560, 'The 4-level severity head of runs 1 to 12 was removed on 13 Dec 2026.', 12.5)]))

# ---------------- Figure 5.9: start-up, fallback and the triage rule (risk_analyzer.py, assessment_module.py) ----------------
FIGS.append(build('fig5_9_inference_optimization', 420, [
    box(10, 10, 270, 110, 'Server start (once)', ['load encoder, heads.npz and', 'labels.json; warm-up prediction'], 'lavender', 13),
    box(320, 30, 250, 70, 'Model files loaded?', [], 'grey', 13.5),
    box(620, 10, 288, 110, 'Yes: model path', ['all windows in one batch;', '9 type probabilities averaged'], 'green', 13),
    box(320, 150, 250, 100, 'No: wording checks only', ['crisis and warning wording;', 'no probabilities or graph'], 'yellow', 13),
    box(620, 285, 288, 125, 'Triage rule', ['crisis wording: Severe case;', "a type's warning sign or Suicidal", 'risk 15% or more: Moderate case;', 'otherwise no case, no level'], 'red', 13),
    box(320, 285, 250, 125, 'Crisis contacts', ['shown to the client for', 'a Severe or Moderate', 'case; the client never', 'sees the probabilities'], 'red', 13),
    box(10, 285, 270, 125, 'Result', ['profile saved encrypted;', 'counselor sees the bars,', 'the reason for a case and', 'the level guide'], 'green', 13),
], [
    arrow(280, 65, 318, 65), arrow(570, 65, 618, 65, 'yes', 594, 50), arrow(445, 100, 445, 148, 'no', 462, 128),
    arrow(764, 120, 764, 283), arrow(570, 225, 618, 320), arrow(620, 347, 572, 347), arrow(320, 347, 282, 347),
]))

# ---------------- Figure 5.10: profiling engine (risk_analyzer.py, clinical_standards.py, client_detail.html) ----------------
FIGS.append(build('fig5_10_demographic_context_flow', 490, [
    box(10, 10, 280, 80, 'Journal entry', ['written by the client'], 'grey'),
    box(320, 10, 290, 80, 'Questionnaires', ['PHQ-9, GAD-7, DASS-21:', 'own bands and triage'], 'grey', flow=False),
    box(640, 10, 268, 80, 'Background answers', ['age, employment, gender;', 'shift only the severity'], 'grey', flow=False),
    box(10, 125, 280, 110, 'Crisis and warning wording', ['suicide, self-harm, danger', "phrases and each type's", 'warning signs in the raw text'], 'red', 13),
    box(320, 125, 290, 110, 'Profiling model (run 13)', ['9 type probabilities,', 'averaged over 256-token', 'windows'], 'yellow'),
    box(640, 125, 268, 110, 'Depression severity (run 6)', ['Depression journals only:', 'from the text, and with the', 'background; display only'], 'blue', 13),
    box(10, 270, 600, 115, '', ['Triage rule (risk_analyzer.triage_decision):',
                               'crisis or danger wording: Severe case, urgent review;',
                               "a type's warning sign or Suicidal risk 15% or more: Moderate case;",
                               'otherwise no case and no level. The severity is not used here.'], 'lavender', 13, flow=False),
    box(665, 270, 243, 115, 'Level guide (reference)', ['for each of the 8 types: the', 'standard, its four levels and', 'the signs it lists; not', 'applied to the journal'], 'blue', 12.5, flow=False),
    box(10, 410, 280, 75, 'Stored (encrypted)', ['AIRiskProfile: level or none,', 'most likely type, profile'], 'green', 13),
    box(320, 410, 290, 75, 'Phase 1 triage', ['opened only by a case', 'from the triage rule'], 'green', 13),
    box(640, 410, 268, 75, 'Counselor view', ['severity strip, two readings;', 'bars open the level guide'], 'green', 13),
], [
    arrow(150, 90, 150, 123), arrow(260, 90, 440, 123),
    arrow(610, 180, 638, 180), arrow(774, 90, 774, 123),
    arrow(150, 235, 150, 268), arrow(465, 235, 465, 268),
    arrow(651, 235, 651, 408),
    arrow(150, 385, 150, 408), arrow(465, 385, 465, 408), arrow(786, 385, 786, 408),
]))

# ---------------- Figure 6.1: TC-02 and TC-04 paths (tests) ----------------
FIGS.append(build('fig6_1_critical_path_integration', 330, [
    box(10, 28, 200, 112, 'PHQ-9 with item 9 > 0', ['test input: item 9 = 1', 'on an otherwise', 'moderate PHQ-9'], 'grey', 13),
    box(235, 28, 205, 112, 'Tier Severe', ['whatever the total score;', "the client's level", 'is raised'], 'red', 13),
    box(465, 28, 210, 112, 'Phase 1 case', ['opened or raised to Severe,', 'status Pending Validation,', 'triage history entry'], 'lavender', 13),
    box(700, 28, 208, 112, 'Alerts', ['counselor: in-app Critical', 'Triage Alert (level, score);', 'client: crisis dialog with', '999, Befrienders, HEAL'], 'green', 13),
    box(10, 205, 200, 115, 'Pending Validation', ['in the shared queue', 'or with the routed', 'counselor'], 'lavender', 13),
    box(235, 205, 205, 115, 'Accepted', ['one conditional UPDATE;', 'a second counselor gets', '409; Phase 2 gets 409', 'until a consultation'], 'lavender', 13),
    box(465, 205, 210, 115, 'Phase 2 validation', ['after a two-way chat, video', 'call or session: type, level,', 'observations and notes', '(encrypted)'], 'yellow', 13),
    box(700, 205, 208, 115, 'Validated', ['Phase 2: Post-Vital;', 'type and level set by the', 'counselor; logged in the', 'history'], 'green', 13),
], [
    arrow(210, 84, 233, 84), arrow(440, 84, 463, 84), arrow(675, 84, 698, 84),
    arrow(210, 262, 233, 262), arrow(440, 262, 463, 262), arrow(675, 262, 698, 262),
], [
    note(10, 6, 700, 'Path A (TC-02): suicidal ideation on PHQ-9 item 9', 13, bold=True),
    note(10, 183, 700, 'Path B (TC-04): two-phase triage state changes', 13, bold=True),
]))

if __name__ == '__main__':
    for name, h in FIGS:
        print(f'{name} {h}')
