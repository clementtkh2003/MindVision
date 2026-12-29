-- schema.sql
-- MindVision Relational Database Schema (MySQL Compatible)

CREATE TABLE IF NOT EXISTS User (
    user_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    user_full_name VARCHAR(255) NOT NULL,
    user_email VARCHAR(254) NOT NULL UNIQUE,
    user_password VARCHAR(255) NOT NULL,
    user_phone_number VARCHAR(50),
    user_role VARCHAR(50) NOT NULL, -- 'Client', 'Counselor', 'Admin'
    user_account_status VARCHAR(50) DEFAULT 'Active', -- 'Active', 'Suspended', 'Deactivated'
    user_token_version INTEGER DEFAULT 1,
    user_email_verified TINYINT(1) NOT NULL DEFAULT 1, -- 0 only for sign-ups left unfinished before 29 Dec 2026 (since then an account is saved after the last step)
    user_last_login DATETIME,
    user_created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    user_updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS Client (
    client_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    user_id INTEGER NOT NULL,
    client_date_of_birth DATE,
    client_gender VARCHAR(50),
    client_age_group VARCHAR(50) DEFAULT 'Prefer not to say',
    client_employment_status VARCHAR(100) DEFAULT 'Prefer not to say',
    client_demographics_completed BOOLEAN DEFAULT FALSE,
    client_mental_health_history TEXT,
    client_triage_notes TEXT,
    client_risk_level VARCHAR(50) DEFAULT 'Minimal',
    client_emergency_contact TEXT,
    FOREIGN KEY(user_id) REFERENCES User(user_id)
);

CREATE TABLE IF NOT EXISTS Counselor (
    counselor_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    user_id INTEGER NOT NULL,
    counselor_qualification TEXT,
    counselor_specialization TEXT,
    counselor_license_number VARCHAR(100),
    counselor_years_experience INTEGER,
    counselor_availability_status VARCHAR(50) DEFAULT 'Available',
    counselor_bio TEXT,
    FOREIGN KEY(user_id) REFERENCES User(user_id)
);

CREATE TABLE IF NOT EXISTS Appointment (
    appoint_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    counselor_id INTEGER NOT NULL,
    appoint_date DATE,
    appoint_start_time TIME,
    appoint_end_time TIME,
    appoint_type VARCHAR(50),
    appoint_status VARCHAR(50) DEFAULT 'Scheduled',
    FOREIGN KEY(client_id) REFERENCES Client(client_id),
    FOREIGN KEY(counselor_id) REFERENCES Counselor(counselor_id)
);

CREATE TABLE IF NOT EXISTS Notification (
    notification_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    user_id INTEGER NOT NULL,
    appointment_id INTEGER,
    notification_title VARCHAR(255),
    notification_message TEXT,
    notification_type VARCHAR(50),
    notification_read_status VARCHAR(50) DEFAULT 'Unread',
    notification_sent_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES User(user_id),
    FOREIGN KEY(appointment_id) REFERENCES Appointment(appoint_id)
);

CREATE TABLE IF NOT EXISTS Chat (
    chat_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    user_id INTEGER NOT NULL, -- Represents the user who owns the chat history (typically Client)
    counselor_id INTEGER, -- Assigned Counselor
    chat_content TEXT,
    chat_type VARCHAR(50) DEFAULT 'Text', -- 'Text', or 'Video call' when client and counselor were both in a video call
    chat_status VARCHAR(50) DEFAULT 'Delivered',
    chat_sent_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    chat_role VARCHAR(50), -- 'Client' or 'Counselor' (who sent it)
    is_deleted TINYINT(1) DEFAULT 0,
    FOREIGN KEY(user_id) REFERENCES User(user_id),
    FOREIGN KEY(counselor_id) REFERENCES Counselor(counselor_id)
);

CREATE TABLE IF NOT EXISTS ClinicalProgress (
    cp_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    counselor_id INTEGER NOT NULL,
    cp_goal_parameter TEXT,
    cp_milestone TEXT,
    cp_activity_notes TEXT,
    cp_time DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(client_id) REFERENCES Client(client_id),
    FOREIGN KEY(counselor_id) REFERENCES Counselor(counselor_id)
);

CREATE TABLE IF NOT EXISTS ClinicalAssessment (
    ca_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    ca_type VARCHAR(50),
    ca_total_score INTEGER,
    ca_status VARCHAR(50) DEFAULT 'Completed',
    ca_journal TEXT,
    ca_subscale_scores VARCHAR(255), -- DASS-21: JSON of the doubled depression, anxiety and stress scores
    ca_submitted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(client_id) REFERENCES Client(client_id)
);

CREATE TABLE IF NOT EXISTS AIRiskProfile (
    risk_profile_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    ca_id INTEGER NOT NULL,
    risk_sentiment_result VARCHAR(50),
    risk_score REAL,
    demographic_context_applied BOOLEAN DEFAULT FALSE,
    demographic_factor_notes TEXT,
    risk_primary_condition VARCHAR(40), -- most likely mental health type (journal profiles)
    risk_profile_detail MEDIUMTEXT, -- AES-256-GCM encrypted JSON: type probabilities, per-type severity, reasons, evidence
    risk_model_version VARCHAR(20),
    risk_generated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    risk_updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(client_id) REFERENCES Client(client_id),
    FOREIGN KEY(ca_id) REFERENCES ClinicalAssessment(ca_id)
);

CREATE TABLE IF NOT EXISTS TriageRecord (
    triage_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    counselor_id INTEGER,
    risk_profile_id INTEGER,
    triage_phase VARCHAR(50) DEFAULT 'Phase 1: Pre-Vital',
    triage_pre_vital_priority VARCHAR(50),
    triage_post_vital_priority VARCHAR(50),
    triage_priority VARCHAR(50),
    triage_notes TEXT,
    triage_vital_notes TEXT,
    triage_status VARCHAR(50) DEFAULT 'Pending',
    triage_reviewed_at DATETIME,
    triage_validated_at DATETIME,
    triage_validated_by INTEGER,
    triage_confirmed_type TEXT, -- AES-256-GCM encrypted: type of issue the counselor confirmed in Phase 2 (Normal or one of the 8 issues)
    FOREIGN KEY(client_id) REFERENCES Client(client_id),
    FOREIGN KEY(counselor_id) REFERENCES Counselor(counselor_id),
    FOREIGN KEY(risk_profile_id) REFERENCES AIRiskProfile(risk_profile_id)
);

CREATE TABLE IF NOT EXISTS Feedback (
    feedback_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    appoint_id INTEGER NOT NULL,
    feedback_rating INTEGER,
    feedback_submitted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    feedback_comment TEXT,
    feedback_status VARCHAR(50) DEFAULT 'Pending Review',
    FOREIGN KEY(client_id) REFERENCES Client(client_id),
    FOREIGN KEY(appoint_id) REFERENCES Appointment(appoint_id)
);

CREATE TABLE IF NOT EXISTS ResourceLibrary (
    lib_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    user_id INTEGER, -- User who uploaded it
    lib_title VARCHAR(255),
    lib_description TEXT,
    lib_type VARCHAR(50),
    lib_category VARCHAR(100),
    lib_created_time DATETIME DEFAULT CURRENT_TIMESTAMP,
    lib_file_path VARCHAR(500),
    lib_image_url VARCHAR(500),
    FOREIGN KEY(user_id) REFERENCES User(user_id)
);

CREATE TABLE IF NOT EXISTS SystemHealthLog (
    health_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    log_time DATETIME DEFAULT CURRENT_TIMESTAMP,
    db_latency_ms REAL,
    ai_latency_ms REAL,
    api_latency_ms REAL,
    status_text VARCHAR(50) DEFAULT 'Operational'
);

CREATE TABLE IF NOT EXISTS SystemIncident (
    incident_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    incident_code VARCHAR(50),
    incident_time DATETIME DEFAULT CURRENT_TIMESTAMP,
    duration_text VARCHAR(50),
    affected_service VARCHAR(100),
    error_title VARCHAR(255),
    error_details TEXT,
    root_cause TEXT,
    resolution TEXT,
    severity VARCHAR(50) DEFAULT 'Medium',
    incident_status VARCHAR(50) DEFAULT 'Resolved'
);

-- One-time codes sent by email: account verification and password reset.
-- Only a hash of the code is stored. A code expires, allows a few attempts and is used once.
CREATE TABLE IF NOT EXISTS AuthCode (
    auth_code_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    user_id INTEGER NOT NULL,
    code_purpose VARCHAR(20) NOT NULL, -- 'reset_password' ('verify_email' until 29 Dec 2026: sign-up codes are no longer saved)
    code_hash VARCHAR(255) NOT NULL,
    code_expires_at DATETIME NOT NULL,
    code_attempts INTEGER DEFAULT 0,
    code_used_at DATETIME,
    code_created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES User(user_id)
);

-- Triage timeline: every Phase 1 event, acceptance, Phase 2 validation, re-classification,
-- archive and counselor change, with who did it, the levels and the notes (notes encrypted).
CREATE TABLE IF NOT EXISTS TriageHistory (
    history_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    triage_id INTEGER,
    history_action VARCHAR(40) NOT NULL,
    history_actor_id INTEGER, -- User who acted, NULL for automated screening
    history_from_level VARCHAR(20),
    history_to_level VARCHAR(20),
    history_notes TEXT,
    history_vital_notes TEXT,
    history_confirmed_type TEXT, -- AES-256-GCM encrypted, set by Phase 2 validation
    history_created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(client_id) REFERENCES Client(client_id),
    FOREIGN KEY(triage_id) REFERENCES TriageRecord(triage_id),
    FOREIGN KEY(history_actor_id) REFERENCES User(user_id)
);

-- Working hours a counselor has set: one row per working weekday (0 = Monday ... 6 = Sunday).
-- A counselor with no rows has not set any, and clients are offered every day from 09:00.
CREATE TABLE IF NOT EXISTS CounselorHours (
    counselor_id INTEGER NOT NULL,
    hours_weekday TINYINT NOT NULL,
    hours_start TIME NOT NULL,
    hours_end TIME NOT NULL,
    PRIMARY KEY (counselor_id, hours_weekday),
    FOREIGN KEY(counselor_id) REFERENCES Counselor(counselor_id)
);

-- Days a counselor is away. While they are, new triage cases go to the shared intake queue.
CREATE TABLE IF NOT EXISTS CounselorLeave (
    leave_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    counselor_id INTEGER NOT NULL,
    leave_start_date DATE NOT NULL, -- first day away
    leave_end_date DATE NOT NULL, -- last day away
    leave_note VARCHAR(255), -- the counselor's own note, never shown to clients
    leave_created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(counselor_id) REFERENCES Counselor(counselor_id)
);

-- Safety plans. Every save adds a row, so earlier versions are kept, and the latest row is the current plan.
CREATE TABLE IF NOT EXISTS SafetyPlan (
    plan_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    counselor_id INTEGER NOT NULL, -- counselor who saved this version
    plan_content MEDIUMTEXT NOT NULL, -- AES-256-GCM encrypted JSON of the six parts
    plan_created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(client_id) REFERENCES Client(client_id),
    FOREIGN KEY(counselor_id) REFERENCES Counselor(counselor_id)
);

-- Who opened a client's record: one row per visit by a counselor or an administrator.
CREATE TABLE IF NOT EXISTS RecordAccessLog (
    access_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    client_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL, -- who opened it
    access_basis VARCHAR(40) NOT NULL, -- 'Assigned counselor', 'Reviewing an intake or request', 'Administrator'
    access_first_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    access_last_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(client_id) REFERENCES Client(client_id),
    FOREIGN KEY(user_id) REFERENCES User(user_id)
);

-- Alert and reminder emails. Written in the same transaction as the event, sent by the alert worker
-- (backend/alert_service.py) and tried again after a failure. They name no client and give no reason.
CREATE TABLE IF NOT EXISTS EmailOutbox (
    mail_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    user_id INTEGER NOT NULL, -- recipient, whose address is read when the email is sent
    mail_key VARCHAR(120) UNIQUE, -- stops the same alert or reminder from being sent twice
    mail_subject VARCHAR(255) NOT NULL,
    mail_body TEXT NOT NULL,
    mail_status VARCHAR(20) DEFAULT 'Pending', -- 'Pending', 'Sent', 'Failed' (gave up), 'Skipped' (too late or account not active)
    mail_attempts INTEGER DEFAULT 0,
    mail_next_try_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    mail_expires_at DATETIME, -- not sent after this, for example once the session has started
    mail_error VARCHAR(255),
    mail_created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    mail_sent_at DATETIME,
    FOREIGN KEY(user_id) REFERENCES User(user_id)
);

-- =========================================================================
-- INDEXES FOR HIGH-FREQUENCY ACCESS & CLINICAL SEARCH
-- MySQL 8 does not support CREATE INDEX IF NOT EXISTS (only MariaDB does).
-- init_db.py skips these when the index already exists (MySQL error 1061).
-- =========================================================================
CREATE INDEX idx_appoint_client_status ON Appointment(client_id, appoint_status);
CREATE INDEX idx_appoint_counselor_date ON Appointment(counselor_id, appoint_date);
CREATE INDEX idx_triage_client_status ON TriageRecord(client_id, triage_status);
CREATE INDEX idx_chat_user_sent ON Chat(user_id, chat_sent_at);
CREATE INDEX idx_notif_user_sent ON Notification(user_id, notification_sent_at);
CREATE INDEX idx_ca_client_time ON ClinicalAssessment(client_id, ca_submitted_at);
CREATE INDEX idx_authcode_user_purpose ON AuthCode(user_id, code_purpose);
CREATE INDEX idx_triage_history_client ON TriageHistory(client_id, history_created_at);
CREATE INDEX idx_leave_counselor_dates ON CounselorLeave(counselor_id, leave_end_date);
CREATE INDEX idx_safety_plan_client ON SafetyPlan(client_id, plan_id);
CREATE INDEX idx_access_client_time ON RecordAccessLog(client_id, access_last_at);
CREATE INDEX idx_access_user_time ON RecordAccessLog(user_id, access_last_at);
CREATE INDEX idx_outbox_due ON EmailOutbox(mail_status, mail_next_try_at);
