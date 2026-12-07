"""The report's Chapter 5/6 flow diagrams, written from the current code (3 Dec 2026).
Run: webapp/venv/Scripts/python.exe -I Documentation/diagrams/src/figures.py  then  render.ps1"""
import sys
sys.path.insert(0, __import__('os').path.dirname(__file__))
from figgen import arrow, box, build, note

FIGS = []

# ---------------- Figure 5.1: field-level encryption (backend/crypto_service.py) ----------------
FIGS.append(build('fig5_1_crypto_engine', 500, [
    box(10, 30, 215, 105, 'Clinical text', ['journal, chat message, triage', 'or vital notes, progress note,', 'type profile (JSON)'], 'grey'),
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
    note(262, 398, 646, 'Encrypted: journals, chat messages, triage and vital notes, triage history notes, progress notes and '
         'the journal type profile. Only the client and the staff allowed to see the record get the decrypted text.', 12.5),
]))

# ---------------- Figure 5.2: PHQ-9 safety path (modules/assessment_module.py) ----------------
FIGS.append(build('fig5_2_api_safety_interceptor', 330, [
    box(10, 10, 195, 120, 'Client submits PHQ-9', ['9 answers, each 0-3;', 'own record only', '(otherwise 403 / 400)'], 'grey'),
    box(235, 10, 225, 120, 'Score and band', ['total 0-27: 0-4 minimal, 5-9 mild,', '10-14 moderate, 15-19 moderately', 'severe (tier Moderate), 20-27 severe'], 'lavender'),
    box(490, 10, 190, 120, 'Item 9 > 0?', ['(better off dead or', 'hurting yourself)', 'yes: tier Severe', 'no: tier from the total'], 'yellow', flow=False),
    box(710, 10, 198, 120, 'Saved', ['ClinicalAssessment and', 'AIRiskProfile; the client\'s level', 'is only ever raised here', '(a counselor lowers it)'], 'lavender'),
    box(640, 180, 268, 140, 'Moderate, Severe or item 9: case', ['Phase 1 case opened, or its priority', 'raised; status Pending Validation;', "routed to the client's counselor,", 'else the shared intake queue;', 'logged in the triage history'], 'lavender'),
    box(340, 180, 270, 140, 'Counselor alert', ['in-app notification with the level', 'and score only (stored', 'unencrypted), e.g. "Critical Triage', 'Alert (Severe PHQ-9 Result)"'], 'green'),
    box(10, 180, 300, 140, 'Reply to the client', ['band in plain words (no tier, no score);', 'Severe or item 9 > 0: crisis dialog', 'with 999 (emergency), Befrienders KL', '03-7627 2929 and Talian HEAL 15555'], 'red'),
], [
    arrow(205, 70, 233, 70), arrow(460, 70, 488, 70), arrow(680, 70, 708, 70),
    arrow(809, 130, 809, 178), arrow(640, 250, 612, 250), arrow(340, 250, 312, 250),
]))

# ---------------- Figure 5.3: two-phase triage (modules/triage_module.py, assessment_module.py) ----------------
FIGS.append(build('fig5_3_two_phase_triage', 330, [
    box(10, 10, 205, 135, 'Phase 1: automated', ['journal, PHQ-9, GAD-7 or DASS-21', 'rated Moderate or Severe, or', 'PHQ-9 item 9 > 0', '-> case Pending Validation'], 'lavender', 13),
    box(240, 10, 200, 135, 'Routing', ["the client's counselor, else the", 'last counselor who took the', 'case (still active), else the', 'shared intake queue'], 'grey', 13),
    box(465, 10, 205, 135, 'Accept case', ['one UPDATE that succeeds only', 'while nobody owns the case;', 'a second counselor gets 409;', 'creates no appointment'], 'lavender', 13),
    box(695, 10, 213, 135, 'Phase 2 validation', ['counselor records vital signs', 'and clinical notes (encrypted),', 'chooses Mild, Moderate or', 'Severe -> status Validated'], 'green', 13),
    box(10, 195, 330, 125, 'Triage history', ['every step is logged: who acted, the level', 'before and after, notes (encrypted);', 'shown as a timeline on the client record'], 'grey', 13),
    box(365, 195, 260, 125, 'Re-classify', ['Mild, Moderate or Severe with a reason;', 'automated results only raise a level,', 'only a counselor lowers it;', 'Minimal comes only from screening'], 'lavender', 13),
    box(650, 195, 258, 125, 'Archive', ['assigned counselor or admin;', 'a Severe case must be', 'validated first; ends the', 'case-based access'], 'red', 13),
], [
    arrow(215, 77, 238, 77), arrow(440, 77, 463, 77), arrow(670, 77, 693, 77),
    arrow(801, 145, 801, 193), arrow(760, 145, 495, 193, via=[(760, 170), (495, 170)]),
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

# ---------------- Figure 5.6: training data (backend/profiling_data.py, summary.json) ----------------
FIGS.append(build('fig5_6_dataset_pipeline', 450, [
    box(10, 30, 290, 72, 'Sarkar (2024)', ['Normal, Depression, Anxiety, Stress,', 'Suicidal, Bipolar, Personality disorder'], 'lavender', 13),
    box(10, 110, 290, 98, 'Low et al. (2020), 13 forums', ['PTSD, eating disorder, substance use,', 'ADHD, autism, psychosis, extra bipolar /', 'personality; non-clinical forums as Normal'], 'lavender', 13),
    box(10, 216, 290, 62, 'Patricia (2024)', ['Health-anxiety posts as Anxiety'], 'lavender', 13),
    box(10, 286, 290, 72, 'DepSeverity (Naseem et al., 2022)', ['Minimal / Mild / Moderate / Severe'], 'blue', 13),
    box(10, 366, 290, 72, 'DepSign (LT-EDI 2022)', ['Not depressed / Moderate / Severe'], 'blue', 13),
    box(340, 30, 265, 140, 'Cleaning', ['HTML entities, links and forum names', 'removed; contractions written out,', 'punctuation removed (same code as', 'the app); texts under 5 words dropped;', 'duplicates and conflicting labels removed'], 'grey', 12.5),
    box(340, 195, 265, 225, 'Labels', ['Type rows: 13 types, about 3,000', 'texts per type (Stress fewer);', 'Sarkar Stress / Normal posts that', 'DepSeverity rates moderate or', 'severe are trained as Depression', '(577); mild ones are left out (281)', 'Severity rows: 4 levels (DepSign', '"moderate" capped at 2,500, plus', '386 of the rest for the sixth run)'], 'grey', 12.5, flow=False),
    box(645, 30, 263, 160, 'Stratified split', ['80% / 10% / 10% by label', '(DepSign keeps its official test', 'set; 2/3 of its dev set is used', 'for training); no text in both', 'training and evaluation'], 'lavender', 13),
    box(645, 230, 263, 160, 'Final data', ['Training: 37,788 rows', 'Validation: 5,227 rows', 'Test: 7,004 rows', 'Each row has a type OR', 'a severity label'], 'green', 13.5, flow=False),
], [
    arrow(300, 66, 338, 80), arrow(300, 158, 338, 130), arrow(300, 247, 338, 150),
    arrow(300, 322, 338, 300), arrow(300, 402, 338, 340),
    arrow(472, 170, 472, 193), arrow(605, 307, 643, 150), arrow(776, 190, 776, 228),
], [note(10, 6, 400, 'Sources (all in the project dataset folder)', 13, bold=True)]))

# ---------------- Figure 5.7: text to model input (backend/text_cleaning.py, risk_analyzer.py, train_profiling_model.py) ----------------
FIGS.append(build('fig5_7_tokenization_tensor_pipeline', 330, [
    box(10, 10, 190, 125, 'Journal text', ['as the client wrote it;', 'the standards engine', 'reads this raw text'], 'grey', 13),
    box(225, 10, 230, 125, 'Cleaning', ['links and forum names removed,', 'quotes straightened, contractions', 'written out, punctuation removed;', 'same code for training and app'], 'lavender', 13),
    box(480, 10, 210, 125, 'WordPiece tokenizer', ['distilbert-base-uncased:', 'lower case, 30,522-word', 'vocabulary; unknown words', 'split into pieces (##)'], 'lavender', 13),
    box(715, 10, 193, 125, 'Windows (app)', ['[CLS] + 126 tokens + [SEP];', 'next window starts 94', 'tokens later (32 shared);', 'up to 40 windows'], 'yellow', 13),
    box(10, 190, 280, 130, 'Training input', ['first 128 tokens (truncated, padded);', 'input_ids + attention_mask;', 'batches of 16, reshuffled each epoch;', '3 epochs, Adam 3e-5 to 0'], 'blue', 13),
    box(330, 190, 270, 130, 'DistilBERT + two heads', ['13 type and 4 severity', 'probabilities for each input', '(Figure 5.8)'], 'lavender', 13),
    box(640, 190, 268, 130, 'Journal result', ['type probabilities averaged', 'over all windows; severity', 'from the most severe window'], 'green', 13),
], [
    arrow(200, 72, 223, 72), arrow(455, 72, 478, 72), arrow(690, 72, 713, 72),
    arrow(585, 135, 150, 188, 'training', 360, 146, via=[(585, 152), (150, 152)]),
    arrow(811, 135, 465, 188, 'app', 640, 162, via=[(811, 168), (465, 168)]),
    arrow(290, 255, 328, 255), arrow(600, 255, 638, 255),
]))

# ---------------- Figure 5.10: profiling engine (risk_analyzer.py, clinical_standards.py) ----------------
FIGS.append(build('fig5_10_demographic_context_flow', 520, [
    box(10, 10, 280, 80, 'Journal entry', ['written by the client'], 'grey'),
    box(320, 10, 290, 80, 'Recent questionnaires', ['PHQ-9, GAD-7 (14 days)', 'DASS-21 (7 days)'], 'grey', flow=False),
    box(640, 10, 268, 80, 'Demographics', ['age group, gender,', 'employment (optional)'], 'grey'),
    box(10, 125, 195, 95, 'Profiling model', ['13 type probabilities', '+ text severity'], 'yellow'),
    box(220, 125, 210, 95, 'Standards engine', ['symptom items of each', "type's standard, with", 'the sentences found'], 'lavender'),
    box(445, 125, 165, 95, 'Crisis check', ['suicide / self-harm', 'phrases'], 'red'),
    box(640, 125, 268, 250, 'Risk index (0-1)', ['tier floor (0 / 0.25 / 0.5 / 0.75)', '+ 0.2 x probability of the type', 'that set the tier;', 'crisis: at least 0.90', '', '+ GFS demographic adjustment', '(within +/-0.10);', 'never changes the tier'], 'blue', flow=False),
    box(10, 255, 600, 145, '', ['Level of each type = highest of: its standard\'s rule on the text, the official',
                               'band of a recent questionnaire, and (depression) the severity head.',
                               'Suicidal risk at 20% or more: at least Moderate (MindVision review flag).',
                               'A type is shown if its probability is 15% or more, or its level is Mild or higher.',
                               'Overall tier = highest level among risk types (ADHD and autism excluded);',
                               'crisis language always makes it Severe.'], 'lavender', 13, flow=False),
    box(10, 425, 280, 85, 'Stored (encrypted)', ['AIRiskProfile: tier, index,', 'primary type, full profile'], 'green'),
    box(320, 425, 290, 85, 'Phase 1 triage', ['opened when the tier is', 'Moderate or Severe'], 'green'),
    box(640, 425, 268, 85, 'Counselor view', ['probability graph + a card per type', 'with level, standard, reasons', 'and sentences'], 'green', 13),
], [
    arrow(107, 90, 107, 123), arrow(200, 90, 300, 123), arrow(260, 90, 500, 123),
    arrow(440, 90, 360, 123), arrow(774, 90, 774, 123),
    arrow(107, 220, 107, 253), arrow(325, 220, 325, 253), arrow(527, 220, 527, 253),
    arrow(610, 327, 638, 327), arrow(150, 400, 150, 423), arrow(465, 400, 465, 423), arrow(774, 375, 774, 423),
]))

# ---------------- Figure 6.1: TC-02 and TC-04 paths (tests) ----------------
FIGS.append(build('fig6_1_critical_path_integration', 330, [
    box(10, 28, 200, 112, 'PHQ-9 with item 9 > 0', ['test input: item 9 = 1', 'on an otherwise', 'moderate PHQ-9'], 'grey', 13),
    box(235, 28, 205, 112, 'Tier Severe', ['whatever the total score;', "the client's level", 'is raised'], 'red', 13),
    box(465, 28, 210, 112, 'Phase 1 case', ['opened or raised to Severe,', 'status Pending Validation,', 'triage history entry'], 'lavender', 13),
    box(700, 28, 208, 112, 'Alerts', ['counselor: in-app Critical', 'Triage Alert (level, score);', 'client: crisis dialog with', '999, Befrienders, HEAL'], 'green', 13),
    box(10, 205, 200, 115, 'Pending Validation', ['in the shared queue', 'or with the routed', 'counselor'], 'lavender', 13),
    box(235, 205, 205, 115, 'Accepted', ['one conditional UPDATE;', 'a second counselor', 'gets 409'], 'lavender', 13),
    box(465, 205, 210, 115, 'Phase 2 validation', ['vital signs and clinical', 'notes (encrypted); Mild,', 'Moderate or Severe'], 'yellow', 13),
    box(700, 205, 208, 115, 'Validated', ['Phase 2: Post-Vital;', 'level set by the counselor;', 'logged in the history'], 'green', 13),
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
