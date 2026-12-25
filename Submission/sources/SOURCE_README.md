# MindVision: AI-Assisted Psychological Risk Profiling System

Final Year Project source code. Clement Tan Kai Hsueh (BI23110244), Faculty of Computing and Informatics,
Universiti Malaysia Sabah. Supervisor: Profesor Madya Dr. Ng Giap Weng.

MindVision is a web-based decision-support system for counselling services. Clients complete PHQ-9, GAD-7 and
DASS-21 check-ins and write journals. A fine-tuned DistilBERT model gives each journal the probability of nine types
(Normal and eight issues). A journal opens a triage case only for crisis wording, a warning sign of one of the eight issues
(`warning_wording.py`) or a Suicidal risk probability of at least 15%, and a counselor validates every case after consulting the client. Clinical text is encrypted per field with AES-256-GCM, and video
consultations use WebRTC. Helplines are one click away on every client page, counselors are alerted to new cases and both sides
reminded of sessions in the app and by email, high-risk clients can have a safety plan, and every client record that staff open is logged.

## Contents

| Path | What it is |
|---|---|
| `webapp/app.py` | Flask application: configuration, Socket.IO, the 11 blueprints, error pages |
| `webapp/modules/` | One blueprint per module (authentication, assessment, AI profiling, triage, progress, appointments, chat and video, resources, feedback, notifications, system monitoring) and `common.py` |
| `webapp/backend/` | Profiling engine (`risk_analyzer.py`, `warning_wording.py`, `clinical_standards.py`), encryption (`crypto_service.py`), email (`mail_service.py`), case alerts and session reminders (`alert_service.py`), and the data, training and evaluation scripts |
| `webapp/backend/models/mindvision_profiler_v2/` | The deployed model (run 13), with its weights, evaluation and measurement files; `severity_run6/` inside it holds run 6's model, which shows the depression severity on journals whose most likely type is Depression (display only) |
| `webapp/backend/models/<other runs>/` | Result files of the earlier training runs (their weights are not included) |
| `webapp/templates/`, `webapp/static/` | Jinja2 pages, CSS and images |
| `webapp/schema.sql` | The 21 MySQL tables |
| `webapp/init_db.py`, `webapp/migrate_db.py` | Seed a database; upgrade an existing one without losing data |
| `webapp/tests/` | Functional test suites (each builds and drops its own database) |

## Requirements

- Python 3.10
- MySQL 8 or MariaDB (for example XAMPP), user `root` with no password by default
- About 4 GB of free memory for TensorFlow

## Setup (Windows)

```
cd webapp
python -m venv venv
venv\Scripts\pip install -r requirements.txt
```

Create the database, then seed it. `init_db.py` empties every table it seeds, so never run it on data you need:

```
mysql -u root -e "CREATE DATABASE mindvision CHARACTER SET utf8mb4"
venv\Scripts\python init_db.py
venv\Scripts\python app.py
```

Open http://localhost:5000. The model loads and warms up for about 10 seconds before the server answers.

Seed logins: `admin@mindvision.com / admin123`, `counselor@mindvision.com / counselor123`,
`client@mindvision.com / client123`.

## Configuration

All settings are environment variables with development defaults: `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`,
`SECRET_KEY`, `MINDVISION_AES_KEY`, `FLASK_ENV` (`production` makes the keys mandatory), `CORS_ORIGIN`, `PORT`,
and optionally `MV_TURN_URL`, `MV_TURN_USERNAME`, `MV_TURN_CREDENTIAL` for a TURN relay.

- Encryption key: in development, if `MINDVISION_AES_KEY` is not set, a random key is created in
  `webapp/.dev_aes_master.key` on first start. Keep that file: records encrypted with it cannot be read without it.
  The key used during development is not included.
- Email: copy `webapp/.mail.env.example` to `webapp/.mail.env` and fill in an SMTP account. Without `MAIL_SERVER`,
  development writes each email (verification and reset codes, case alerts, session reminders) to
  `webapp/dev_mail_outbox.log` instead. `MAIL_APP_URL` (optional) is the address the alerts and reminders give for signing in.

## Tests

Each suite creates and drops its own throwaway database. Older suites register clients, so set
`MV_SKIP_EMAIL_VERIFICATION=1` for them:

```
cd webapp
set MV_SKIP_EMAIL_VERIFICATION=1
venv\Scripts\python tests\test_profiler_v2.py
```

## Not included

- `webapp/venv/` (recreate it with `requirements.txt`).
- The training datasets (public sources: Sarkar 2024, Low et al. 2020, Patricia 2024, DepSeverity) and the
  external test sets (Hasan & Saquer 2025); see the thesis, Table 2.1b. The data and training scripts in
  `webapp/backend/` rebuild the splits from them.
- Weights of the earlier training runs, databases and their backups, and the development encryption key.
