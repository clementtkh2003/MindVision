import os
import time
import queue
import threading
import logging
from datetime import datetime, timedelta, date as date_cls
from functools import wraps
from contextlib import contextmanager
from collections import deque
import pymysql
from flask import request, jsonify, redirect, url_for, session, current_app
from backend.risk_analyzer import RiskAnalyzer
from backend.crypto_service import encrypt_text, decrypt_text, is_encrypted

logger = logging.getLogger('MindVision.Common')

risk_analyzer_model = RiskAnalyzer()
SERVER_START_TIME = datetime.utcnow()

# Thread-safe rolling API request duration buffer for authentic telemetry
_RECENT_API_LATENCIES = deque(maxlen=100)


# JSON fields that must always be text. A number, list or object in one of these
# is rejected with 400 before the route runs (see app.py), instead of failing later.
TEXT_FIELDS = {
    'name', 'email', 'password', 'old_password', 'new_password', 'phone_number', 'emergency_contact',
    'gender', 'age_group', 'employment_status', 'journal', 'type', 'message', 'comment',
    'title', 'category', 'lib_type', 'description', 'image_url', 'file_path',
    'goal', 'milestone', 'notes', 'vital_notes', 'clinical_notes', 'validated_priority', 'risk_level',
    'date', 'time', 'response', 'outcome', 'status',
    'incident_code', 'affected_service', 'error_title', 'error_details', 'root_cause',
    'resolution', 'severity', 'incident_status', 'duration_text',
    'specialization', 'qualification', 'license_number', 'bio',
    'code', 'confirm_password', 'reason',
    'start_date', 'end_date', 'note',
    'warning_signs', 'own_coping', 'distractions', 'support_people', 'professionals', 'safer_surroundings',
}


def first_non_text_field(data):
    """Returns the first known text field whose value is present but not a string, else None."""
    if not isinstance(data, dict):
        return None
    for key in TEXT_FIELDS:
        value = data.get(key)
        if value is not None and not isinstance(value, str):
            return key
    return None


def record_api_latency(duration_ms: float):
    """Records real request duration for clinical infrastructure telemetry."""
    if duration_ms is not None and duration_ms >= 0:
        _RECENT_API_LATENCIES.append(duration_ms)


# =========================================================================
# THREAD-SAFE DATABASE CONNECTION POOLING (RELIABILITY & CONCURRENCY)
# =========================================================================

class PooledConnectionWrapper:
    """Wraps a PyMySQL connection so .close() safely recycles it to the pool instead of closing socket."""
    def __init__(self, raw_conn, pool):
        self._raw_conn = raw_conn
        self._pool = pool
        self._closed = False

    def close(self):
        if not self._closed:
            self._closed = True
            self._pool.return_connection(self._raw_conn)

    def cursor(self, *args, **kwargs):
        return self._raw_conn.cursor(*args, **kwargs)

    def commit(self):
        return self._raw_conn.commit()

    def rollback(self):
        return self._raw_conn.rollback()

    def ping(self, reconnect=True):
        return self._raw_conn.ping(reconnect=reconnect)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def __getattr__(self, name):
        return getattr(self._raw_conn, name)


class DBPool:
    """Thread-safe connection pool with health ping and automatic socket recycling."""
    def __init__(self, max_connections=20):
        self.max_connections = max_connections
        self.pool = queue.Queue(maxsize=max_connections)
        self.current_connections = 0
        self.lock = threading.Lock()

    def _create_raw_conn(self):
        return pymysql.connect(
            host=os.environ.get('DB_HOST', 'localhost'),
            user=os.environ.get('DB_USER', 'root'),
            password=os.environ.get('DB_PASSWORD', ''),
            database=os.environ.get('DB_NAME', 'mindvision'),
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=10,
            autocommit=False
        )

    def get_connection(self, timeout=10):
        # 1. Check for idle connection in queue
        try:
            raw_conn = self.pool.get_nowait()
            try:
                raw_conn.ping(reconnect=True)
                return PooledConnectionWrapper(raw_conn, self)
            except Exception:
                try:
                    raw_conn.close()
                except Exception:
                    pass
                with self.lock:
                    self.current_connections = max(0, self.current_connections - 1)
        except queue.Empty:
            pass

        # 2. Spawn a new connection if under capacity
        with self.lock:
            if self.current_connections < self.max_connections:
                self.current_connections += 1
                try:
                    raw_conn = self._create_raw_conn()
                    return PooledConnectionWrapper(raw_conn, self)
                except Exception:
                    self.current_connections -= 1
                    raise

        # 3. Wait for returned connection
        raw_conn = self.pool.get(block=True, timeout=timeout)
        try:
            raw_conn.ping(reconnect=True)
            return PooledConnectionWrapper(raw_conn, self)
        except Exception:
            try:
                raw_conn.close()
            except Exception:
                pass
            with self.lock:
                self.current_connections = max(0, self.current_connections - 1)
            raw_conn = self._create_raw_conn()
            with self.lock:
                self.current_connections += 1
            return PooledConnectionWrapper(raw_conn, self)

    def return_connection(self, raw_conn):
        try:
            raw_conn.rollback()  # Ensure no uncommitted transaction leaks
            self.pool.put_nowait(raw_conn)
        except (queue.Full, Exception):
            try:
                raw_conn.close()
            except Exception:
                pass
            with self.lock:
                self.current_connections = max(0, self.current_connections - 1)


_DB_POOL = DBPool(max_connections=20)


def get_db():
    """Retrieves a thread-safe pooled database connection with active health validation."""
    return _DB_POOL.get_connection()


@contextmanager
def db_transaction():
    """
    Context manager for single atomic database transactions.
    Automatically commits on normal exit and rolls back on unhandled exception.
    Always safely closes/recycles connection in finally block.
    """
    conn = get_db()
    try:
        with conn.cursor() as cur:
            yield conn, cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _revalidate_active_account(user_id: int):
    """
    Checks that the user exists, is in Active status, and fetches user_token_version.
    If the account has been Suspended or Deactivated, invalidates session immediately.
    """
    try:
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT user_id, user_full_name, user_email, user_role, user_account_status,
                           IFNULL(user_token_version, 1) as user_token_version 
                    FROM User WHERE user_id = %s
                """, (user_id,))
                user = cur.fetchone()
        finally:
            conn.close()

        if not user or user.get('user_account_status') in ['Suspended', 'Deactivated']:
            session.clear()
            return None
        return user
    except Exception as e:
        logger.warning(f"Error checking user account status: {e}")
        return None


def _validate_current_user_account():
    """
    Strictly revalidates account status, role, and credential version on EVERY request (browser session cookie):
      - Validates that the account exists and is in 'Active' status (rejects 'Suspended'/'Deactivated').
      - Compares session_version against database user_token_version (revoking on password reset).
      - Dynamically synchronizes role changes from database into session.
    Returns the active user dict if authorized; otherwise clears session and returns None.
    """
    # Flask browser session cookie
    user_id = session.get('user_id')
    if not user_id:
        return None

    active_user = _revalidate_active_account(user_id)
    if not active_user:
        session.clear()
        return None

    # Check session version against user_token_version in database
    db_version = active_user.get('user_token_version', 1)
    session_ver = session.get('session_version')
    if session_ver is not None and session_ver != db_version:
        logger.warning(f"Session revoked due to password or credential change for user_id={user_id}")
        session.clear()
        return None

    # Track current session version
    session['session_version'] = db_version

    # Dynamically update role from database (so role changes take effect immediately)
    current_db_role = (active_user['user_role'] or 'client').lower()
    session['role'] = current_db_role
    session['user_role'] = current_db_role

    return active_user


def _authenticate_request():
    """Backwards-compatible wrapper delegating to _validate_current_user_account()."""
    return _validate_current_user_account()


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        active_user = _validate_current_user_account()
        if not active_user:
            if request.path.startswith('/api/'):
                return jsonify({'status': 'error', 'message': 'Session expired, revoked, or account is inactive. Please log in again.'}), 401
            return redirect(url_for('auth_module.login'))
        return f(*args, **kwargs)
    return decorated_function


def roles_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            active_user = _validate_current_user_account()
            if not active_user:
                if request.path.startswith('/api/'):
                    return jsonify({'status': 'error', 'message': 'Session expired, revoked, or account is inactive. Please log in again.'}), 401
                return redirect(url_for('auth_module.login'))
            user_role = (session.get('role') or session.get('user_role') or '').lower()
            allowed = [r.lower() for r in roles]
            if user_role not in allowed:
                if request.path.startswith('/api/'):
                    return jsonify({'status': 'error', 'message': 'Access denied: insufficient permissions.'}), 403
                return redirect(url_for('auth_module.index'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator


# A session can be rated once it was agreed by both sides, its start time has passed,
# and it has no feedback yet. Used with the Appointment table aliased as "a".
FEEDBACK_ELIGIBLE_SQL = """
    a.appoint_status IN ('Scheduled', 'Confirmed', 'Completed')
    AND a.appoint_date IS NOT NULL
    AND TIMESTAMP(a.appoint_date, COALESCE(a.appoint_start_time, '00:00:00')) <= NOW()
    AND NOT EXISTS (SELECT 1 FROM Feedback f WHERE f.appoint_id = a.appoint_id)
"""


# An agreed session that has not ended yet. Past sessions are closed by the counselor
# (Completed / No-show) and do not keep a counselor attached to the client.
UPCOMING_SESSION_SQL = """
    appoint_date IS NOT NULL
    AND TIMESTAMP(appoint_date, COALESCE(appoint_end_time, ADDTIME(appoint_start_time, '00:50:00'), '23:59:59')) >= NOW()
"""


# How a session is held (Appointment.appoint_type; chosen when it is booked or arranged, since 20 Dec 2026).
# Sessions booked before that have no type and are shown as video calls, the system's online default.
MEETING_TYPES = ('Video call', 'Chat', 'In person')
DEFAULT_MEETING_TYPE = 'Video call'
# The join button turns on this long before the start and stays on until the session ends
JOIN_OPENS_BEFORE = timedelta(minutes=10)
_DEFAULT_SESSION_LENGTH = timedelta(minutes=50)


def _as_timedelta(value):
    """PyMySQL returns TIME columns as timedelta; accept 'HH:MM[:SS]' strings too."""
    if isinstance(value, timedelta):
        return value
    if isinstance(value, str) and value:
        parts = [int(x) for x in value.split(':')]
        return timedelta(hours=parts[0], minutes=parts[1], seconds=parts[2] if len(parts) > 2 else 0)
    return None


def day_text(value):
    """A date or datetime as '5 Jan 2027'."""
    return f'{value.day} {value:%b %Y}'


def time_str(value):
    """A TIME value as 'HH:MM:SS' (str() of PyMySQL's timedelta gives '9:00:00', so a page cutting it to 5 characters showed '9:00:')."""
    td = _as_timedelta(value)
    if td is None:
        return None
    total = int(td.total_seconds())
    return f'{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}'


def session_timing(row, now=None):
    """
    Adds to an appointment row (raw DB values): meeting_type, upcoming (agreed and not ended yet),
    join_open (from JOIN_OPENS_BEFORE before the start until the end) and join_opens_at ('YYYY-MM-DD HH:MM').
    Only agreed sessions ('Scheduled', 'Confirmed') can be joined. The video room itself is not limited to
    these times (check_consultation_access); the window only decides when the pages show the button.
    """
    kind = row.get('appoint_type')
    row['meeting_type'] = kind if kind in MEETING_TYPES else DEFAULT_MEETING_TYPE
    row['upcoming'] = row['join_open'] = False
    row['join_opens_at'] = None
    day, start = row.get('appoint_date'), _as_timedelta(row.get('appoint_start_time'))
    if row.get('appoint_status') not in ('Scheduled', 'Confirmed') or start is None:
        return row
    if isinstance(day, str):
        day = datetime.strptime(day[:10], '%Y-%m-%d').date()
    if not isinstance(day, date_cls):
        return row
    begins = datetime.combine(day, datetime.min.time()) + start
    end = _as_timedelta(row.get('appoint_end_time'))
    ends = datetime.combine(day, datetime.min.time()) + end if end is not None else begins + _DEFAULT_SESSION_LENGTH
    opens = begins - JOIN_OPENS_BEFORE
    now = now or datetime.now()
    row['upcoming'] = now < ends
    row['join_open'] = opens <= now < ends
    row['join_opens_at'] = opens.strftime('%Y-%m-%d %H:%M')
    return row


# Triage cases that have ended and no longer link a counselor to the client:
# 'Archived' (closed by the counselor) and 'Transferred' (the client changed counselor).
CLOSED_TRIAGE_SQL = "('Archived', 'Transferred')"
CLOSED_TRIAGE_STATUSES = ('Archived', 'Transferred')


# Crisis contacts in Malaysia. Shown straight after a flagged result and, since 25 Dec 2026, open to every client at
# any time (app.py gives them to every page). Hours checked on 25 Dec 2026.
CRISIS_SUPPORT = {
    'title': 'You do not have to face this alone',
    'message': ('If you are thinking about harming yourself or feel unsafe right now, '
                'please contact one of these services or someone you trust.'),
    'contacts': [
        {'name': 'Emergency services', 'number': '999', 'hours': 'Immediate danger'},
        {'name': 'Befrienders Kuala Lumpur', 'number': '03-7627 2929', 'hours': '24 hours, every day'},
        {'name': 'Talian HEAL (Ministry of Health)', 'number': '15555', 'hours': '8 am to midnight, every day'},
    ],
}


# Limits a query on a counselor_id column to counselors who can sign in
ACTIVE_COUNSELOR_SQL = """counselor_id IN (
            SELECT ac.counselor_id FROM Counselor ac JOIN User au ON au.user_id = ac.user_id
            WHERE IFNULL(au.user_account_status, 'Active') = 'Active')"""


def counselor_is_active(cur, counselor_id):
    """False for a suspended or deactivated counselor account."""
    cur.execute("""
        SELECT 1 FROM Counselor c JOIN User u ON u.user_id = c.user_id
        WHERE c.counselor_id = %s AND IFNULL(u.user_account_status, 'Active') = 'Active'
    """, (counselor_id,))
    return cur.fetchone() is not None


def counselor_leave(cur, counselor_id, day=None):
    """The leave that covers this day (today by default) as {'leave_start_date', 'leave_end_date'}, else None."""
    cur.execute("""
        SELECT leave_start_date, leave_end_date FROM CounselorLeave
        WHERE counselor_id = %s AND COALESCE(CAST(%s AS DATE), CURDATE()) BETWEEN leave_start_date AND leave_end_date
        ORDER BY leave_end_date DESC LIMIT 1
    """, (counselor_id, day))
    return cur.fetchone()


def counselors_to_alert(cur, client_id=None, exclude_counselor_id=None):
    """
    Counselors who can take a case from the shared intake queue today: active account, available, not on leave,
    and not one this client has left (that counselor cannot see or accept the case).
    Returns rows with counselor_id and user_id.
    """
    cur.execute("""
        SELECT c.counselor_id, u.user_id
        FROM Counselor c JOIN User u ON u.user_id = c.user_id
        WHERE c.counselor_availability_status = 'Available'
          AND IFNULL(u.user_account_status, 'Active') = 'Active'
          AND c.counselor_id <> COALESCE(%s, 0)
          AND NOT EXISTS (SELECT 1 FROM CounselorLeave lv
                          WHERE lv.counselor_id = c.counselor_id
                            AND CURDATE() BETWEEN lv.leave_start_date AND lv.leave_end_date)
          AND NOT EXISTS (SELECT 1 FROM TriageRecord tx
                          WHERE tx.client_id = %s AND tx.counselor_id = c.counselor_id
                            AND tx.triage_status = 'Transferred')
        ORDER BY c.counselor_id
    """, (exclude_counselor_id, client_id))
    return cur.fetchall()


def admins_to_alert(cur):
    """User ids of the administrators who can sign in."""
    cur.execute("""SELECT user_id FROM User
                   WHERE user_role = 'Admin' AND IFNULL(user_account_status, 'Active') = 'Active' ORDER BY user_id""")
    return [row['user_id'] for row in cur.fetchall()]


def notify(cur, user_id, title, message, kind, appointment_id=None):
    """Adds one in-app notification. Notifications are stored unencrypted: level only, never the type or a reason."""
    cur.execute("""
        INSERT INTO Notification (user_id, appointment_id, notification_title, notification_message, notification_type)
        VALUES (%s, %s, %s, %s, %s)
    """, (user_id, appointment_id, title, message, kind))


def resolve_assigned_counselor(cur, client_id):
    """The client's current counselor: next agreed or invited session, else the owner of an open (not closed) case.
    Only counselors with an active account count: a suspended one cannot see an alert or answer a message."""
    cur.execute(f"""
        SELECT counselor_id FROM Appointment
        WHERE client_id = %s AND appoint_status IN ('Scheduled', 'Pending Client', 'Confirmed')
          AND {UPCOMING_SESSION_SQL}
          AND {ACTIVE_COUNSELOR_SQL}
        ORDER BY appoint_date ASC, appoint_start_time ASC LIMIT 1
    """, (client_id,))
    app_couns = cur.fetchone()
    if app_couns and app_couns['counselor_id']:
        return app_couns['counselor_id']

    cur.execute(f"""
        SELECT counselor_id FROM TriageRecord
        WHERE client_id = %s AND counselor_id IS NOT NULL AND triage_status NOT IN {CLOSED_TRIAGE_SQL}
          AND {ACTIVE_COUNSELOR_SQL}
        ORDER BY triage_id DESC LIMIT 1
    """, (client_id,))
    triage_couns = cur.fetchone()
    if triage_couns and triage_couns['counselor_id']:
        return triage_couns['counselor_id']
    return None


# ---- What clients see about their own results ----
# Clients see their questionnaire results as symptom levels in plain words, using the
# official PHQ-9 and GAD-7 bands. The triage tier (Minimal..Severe) and AI journal scores
# stay counselor-only; a journal's level is discussed by the counselor, not shown to the client.
SYMPTOM_BANDS = {
    'PHQ-9': {'max': 27, 'topic': 'depression', 'bands': [
        (0, 'minimal', 'minimal'), (5, 'mild', 'mild'), (10, 'moderate', 'moderate'),
        (15, 'moderately severe', 'moderate'), (20, 'severe', 'severe')]},
    'GAD-7': {'max': 21, 'topic': 'anxiety', 'bands': [
        (0, 'minimal', 'minimal'), (5, 'mild', 'mild'), (10, 'moderate', 'moderate'),
        (15, 'severe', 'severe')]},
    # DASS-21 subscales, doubled scores 0-42 (Lovibond & Lovibond, 1995)
    'DASS-21 depression': {'max': 42, 'topic': 'depression', 'bands': [
        (0, 'normal', 'minimal'), (10, 'mild', 'mild'), (14, 'moderate', 'moderate'),
        (21, 'severe', 'severe'), (28, 'extremely severe', 'severe')]},
    'DASS-21 anxiety': {'max': 42, 'topic': 'anxiety', 'bands': [
        (0, 'normal', 'minimal'), (8, 'mild', 'mild'), (10, 'moderate', 'moderate'),
        (15, 'severe', 'severe'), (20, 'extremely severe', 'severe')]},
    'DASS-21 stress': {'max': 42, 'topic': 'stress', 'bands': [
        (0, 'normal', 'minimal'), (15, 'mild', 'mild'), (19, 'moderate', 'moderate'),
        (26, 'severe', 'severe'), (34, 'extremely severe', 'severe')]},
}

# DASS-21 items (1-based) of each subscale; the subscale score is the item sum doubled
DASS21_SUBSCALES = {
    'depression': (3, 5, 10, 13, 16, 17, 21),
    'anxiety': (2, 4, 7, 9, 15, 19, 20),
    'stress': (1, 6, 8, 11, 12, 14, 18),
}
DASS21_TIER = {'normal': 'Minimal', 'mild': 'Mild', 'moderate': 'Moderate', 'severe': 'Severe', 'extremely severe': 'Severe'}


def dass21_scores(answers):
    """{'depression': d, 'anxiety': a, 'stress': s} doubled scores from 21 answers (0-3 each)."""
    return {name: 2 * sum(answers[i - 1] for i in items) for name, items in DASS21_SUBSCALES.items()}


def parse_subscales(raw):
    """Stored DASS-21 subscale JSON -> dict (empty dict if missing or unreadable)."""
    import json
    try:
        data = json.loads(raw) if raw else {}
        return {k: int(v) for k, v in data.items() if k in DASS21_SUBSCALES}
    except (ValueError, TypeError, AttributeError):
        return {}


def expand_questionnaire(ca_type, total, subscales_raw):
    """One stored questionnaire -> [(scale, score)]: PHQ-9 and GAD-7 as they are, DASS-21 as its 3 subscales."""
    if ca_type == 'DASS-21':
        return [(f'DASS-21 {name}', score) for name, score in parse_subscales(subscales_raw).items()]
    if ca_type in ('PHQ-9', 'GAD-7') and total is not None:
        return [(ca_type, total)]
    return []


def symptom_band(ca_type, score):
    """Plain-language band for a PHQ-9 / GAD-7 total or a DASS-21 subscale, or None for other types."""
    spec = SYMPTOM_BANDS.get(ca_type)
    if spec is None or score is None:
        return None
    band, badge = 'minimal', 'minimal'
    for low, name, css_class in spec['bands']:
        if score >= low:
            band, badge = name, css_class
    return {'band': band, 'badge': badge, 'max': spec['max'], 'topic': spec['topic']}


def questionnaire_message(ca_type, score, counselor_notified):
    """The sentence a client sees after submitting a PHQ-9 or GAD-7."""
    info = symptom_band(ca_type, score)
    level = 'minimal or no' if info['band'] == 'minimal' else info['band']
    result = f"Your answers suggest {level} {info['topic']} symptoms ({ca_type}: {score} out of {info['max']})."
    if counselor_notified:
        next_step = 'A counselor has been told and will follow up with you.'
    elif info['band'] == 'minimal':
        next_step = 'Checking in again in about two weeks shows how things change.'
    elif info['band'] == 'mild':
        next_step = 'The resource library has ideas that may help. Check in again in about two weeks.'
    else:
        next_step = 'Talking with a counselor can help with this. You can find one from your dashboard.'
    return f'{result} {next_step}'


def dass21_message(subscales, counselor_notified):
    """The sentence a client sees after submitting a DASS-21 (official bands in plain words)."""
    parts = []
    worst = 'normal'
    order = ['normal', 'mild', 'moderate', 'severe', 'extremely severe']
    for name in ('depression', 'anxiety', 'stress'):
        band = symptom_band(f'DASS-21 {name}', subscales[name])['band']
        parts.append(f'{band} {name}')
        if order.index(band) > order.index(worst):
            worst = band
    scores = ', '.join(f'{n} {subscales[n]}' for n in ('depression', 'anxiety', 'stress'))
    result = (f"Your answers suggest {parts[0]}, {parts[1]} and {parts[2]} levels over the past week "
              f"(DASS-21: {scores}, each out of 42).")
    if counselor_notified:
        next_step = 'A counselor has been told and will follow up with you.'
    elif worst == 'normal':
        next_step = 'Checking in again in a week or two shows how things change.'
    elif worst == 'mild':
        next_step = 'The resource library has ideas that may help. Check in again in a week or two.'
    else:
        next_step = 'Talking with a counselor can help with this. You can find one from your dashboard.'
    return f'{result} {next_step}'


def journal_message(counselor_notified, has_counselor):
    """The sentence a client sees after submitting a journal entry (no AI level or score)."""
    if counselor_notified:
        return 'Thank you for writing. A counselor has been asked to read this entry and will follow up with you.'
    if has_counselor:
        return 'Thank you for writing. Your counselor can read this entry.'
    return 'Thank you for writing. Your entry has been saved.'


def client_background(cur, client_id):
    """The client's background answers as risk_analyzer.analyze_journal takes them (only for the depression
    severity's "with background" reading, backend/background_context.py)."""
    cur.execute("""SELECT client_age_group, client_gender, client_employment_status
                   FROM Client WHERE client_id = %s""", (client_id,))
    row = cur.fetchone() or {}
    return {'age_group': row.get('client_age_group'), 'gender': row.get('client_gender'),
            'employment_status': row.get('client_employment_status')}


def latest_checkins(cur, client_id):
    """Latest PHQ-9, GAD-7 and DASS-21 (3 subscales) result for the client, in plain words (dashboard card)."""
    cur.execute("""
        SELECT ca_type, ca_total_score, ca_subscale_scores, ca_submitted_at FROM ClinicalAssessment
        WHERE client_id = %s AND ca_status = 'Completed' AND ca_type IN ('PHQ-9', 'GAD-7', 'DASS-21')
        ORDER BY ca_submitted_at DESC, ca_id DESC
    """, (client_id,))
    latest = {}
    for row in cur.fetchall():
        for scale, score in expand_questionnaire(row['ca_type'], row['ca_total_score'], row.get('ca_subscale_scores')):
            if scale not in latest:
                info = symptom_band(scale, score)
                latest[scale] = {'type': scale, 'score': score, 'date': str(row['ca_submitted_at'])[:10], **info}
    order = ('PHQ-9', 'GAD-7', 'DASS-21 depression', 'DASS-21 anxiety', 'DASS-21 stress')
    return [latest[t] for t in order if t in latest]


def log_triage_event(cur, client_id, triage_id, action, actor_user_id=None,
                     from_level=None, to_level=None, notes=None, vital_notes=None, confirmed_type=None):
    """
    Adds one entry to the client's triage timeline (TriageHistory): who did what, the levels
    before and after, and the notes they wrote. Notes are encrypted like all clinical text.
    actor_user_id is None for automated screening.
    """
    cur.execute("""
        INSERT INTO TriageHistory (client_id, triage_id, history_action, history_actor_id,
                                   history_from_level, history_to_level, history_notes, history_vital_notes,
                                   history_confirmed_type)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (client_id, triage_id, action, actor_user_id, from_level, to_level,
          encrypt_text(notes) if notes else None, encrypt_text(vital_notes) if vital_notes else None,
          encrypt_text(confirmed_type) if confirmed_type else None))


def release_counselor_clients(cur, counselor_id, actor_user_id):
    """
    An admin suspended or deactivated this counselor. Their cases still in Phase 1 go back to the shared intake
    queue (keeping their notes and level) and their sessions that have not started are cancelled, so no client
    waits for someone who cannot sign in. Validated cases stay on record; a new result for those clients is routed
    to the shared queue, because only active counselors are routed to (resolve_assigned_counselor).
    Returns {'cases': n, 'sessions': n}.
    """
    cur.execute("""
        SELECT t.triage_id, t.client_id, t.triage_priority
        FROM TriageRecord t
        WHERE t.counselor_id = %s AND t.triage_status IN ('Pending', 'Pending Validation', 'Accepted')
        FOR UPDATE
    """, (counselor_id,))
    cases = cur.fetchall()
    for case in cases:
        cur.execute("""
            UPDATE TriageRecord SET counselor_id = NULL, triage_status = 'Pending Validation', triage_reviewed_at = NOW()
            WHERE triage_id = %s
        """, (case['triage_id'],))
        log_triage_event(cur, case['client_id'], case['triage_id'], 'Counselor changed', actor_user_id,
                         to_level=case['triage_priority'],
                         notes="The counselor's account is no longer active; the case is back in the shared Phase 1 queue.")

    cur.execute("""
        SELECT a.appoint_id, a.appoint_date, c.user_id
        FROM Appointment a JOIN Client c ON c.client_id = a.client_id
        WHERE a.counselor_id = %s AND a.appoint_status IN ('Pending Counselor', 'Pending Client', 'Scheduled', 'Confirmed')
          AND (a.appoint_date IS NULL OR TIMESTAMP(a.appoint_date, COALESCE(a.appoint_start_time, '00:00:00')) > NOW())
        FOR UPDATE
    """, (counselor_id,))
    sessions = cur.fetchall()
    for s in sessions:
        cur.execute("UPDATE Appointment SET appoint_status = 'Cancelled' WHERE appoint_id = %s", (s['appoint_id'],))
        cur.execute("""
            INSERT INTO Notification (user_id, appointment_id, notification_title, notification_message, notification_type)
            VALUES (%s, %s, 'Appointment Cancelled', %s, 'Appointment')
        """, (s['user_id'], s['appoint_id'],
              f"Your counselor is no longer available, so the session on {s['appoint_date'] or 'the requested date'} "
              "was cancelled. Please book a session with another counselor."))

    if cases:
        for row in counselors_to_alert(cur, exclude_counselor_id=counselor_id):
            notify(cur, row['user_id'], 'Cases waiting in the intake queue',
                   f"{len(cases)} case(s) from a counselor who is no longer available are waiting "
                   "in the Phase 1 intake queue.", 'Triage')
    return {'cases': len(cases), 'sessions': len(sessions)}


# What counts as consulting the client before Phase 2 validation (case_consultation), in the words the pages show
CONSULTATION_RULE = ('a chat in which you and the client have both written, a video call you both joined, '
                     'or a session marked Completed')
# Timeline entries after which a new consultation is needed: the case was assigned to the counselor
# (opened for them, accepted, or given to a new counselor), its priority was raised, or it was last confirmed.
_CONSULTATION_RESET_ACTIONS = ('Phase 1 opened', 'Accepted', 'Counselor changed', 'Phase 1 priority raised',
                               'Phase 2 validated', 'Re-classified')


def case_consultation(cur, triage_row):
    """
    Phase 2 validation needs a consultation between the client and the case's counselor, held after the
    case was assigned to that counselor and after the case's latest raise, validation or re-classification.
    Any one of these counts: a chat in which both have written, a video call both joined (logged by the
    video room as a 'Video call' chat row), or a booked session the counselor marked Completed.
    triage_row needs triage_id, client_id, counselor_id and triage_reviewed_at (used when the case has no
    timeline entry). Returns {'consulted': bool, 'how': 'chat' | 'video call' | 'session' | None, 'since': datetime}.
    """
    counselor_id = triage_row.get('counselor_id')
    result = {'consulted': False, 'how': None, 'since': None}
    if not counselor_id or not triage_row.get('triage_id'):
        return result
    placeholders = ', '.join(['%s'] * len(_CONSULTATION_RESET_ACTIONS))
    cur.execute(f"""
        SELECT MAX(history_created_at) AS since FROM TriageHistory
        WHERE triage_id = %s AND history_action IN ({placeholders})
    """, (triage_row['triage_id'], *_CONSULTATION_RESET_ACTIONS))
    row = cur.fetchone() or {}
    since = row.get('since') or triage_row.get('triage_reviewed_at') or datetime(1970, 1, 1)
    result['since'] = since

    cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (triage_row['client_id'],))
    client = cur.fetchone()
    if not client:
        return result
    cur.execute("""
        SELECT COUNT(DISTINCT chat_role) AS sides FROM Chat
        WHERE user_id = %s AND counselor_id = %s AND chat_sent_at >= %s
          AND IFNULL(chat_type, 'Text') = 'Text' AND chat_role IN ('Client', 'Counselor')
          AND (is_deleted IS NULL OR is_deleted = 0)
    """, (client['user_id'], counselor_id, since))
    if (cur.fetchone() or {}).get('sides', 0) >= 2:
        result.update(consulted=True, how='chat')
        return result
    cur.execute("""
        SELECT 1 FROM Chat
        WHERE user_id = %s AND counselor_id = %s AND chat_type = 'Video call' AND chat_sent_at >= %s
        LIMIT 1
    """, (client['user_id'], counselor_id, since))
    if cur.fetchone():
        result.update(consulted=True, how='video call')
        return result
    # A session counts if it ended after `since` (one under way when the case was raised still counts)
    cur.execute("""
        SELECT 1 FROM Appointment
        WHERE client_id = %s AND counselor_id = %s AND appoint_status = 'Completed' AND appoint_date IS NOT NULL
          AND TIMESTAMP(appoint_date, COALESCE(appoint_end_time, ADDTIME(appoint_start_time, '00:50:00'), '23:59:59')) >= %s
        LIMIT 1
    """, (triage_row['client_id'], counselor_id, since))
    if cur.fetchone():
        result.update(consulted=True, how='session')
    return result


def client_left_counselor(cur, client_id, counselor_id):
    """True if this client changed counselor away from this counselor ('Transferred' case).
    That counselor is kept out of the client's shared-queue intake; the client can still
    choose them again by requesting a session."""
    cur.execute("""
        SELECT 1 FROM TriageRecord
        WHERE client_id = %s AND counselor_id = %s AND triage_status = 'Transferred' LIMIT 1
    """, (client_id, counselor_id))
    return cur.fetchone() is not None


def check_consultation_access(client_id):
    """
    Consultation chat and video calls are private between a client and their
    assigned counselor. Administrators are excluded, even though they can see
    the rest of the client record.
    """
    user_role = (session.get('role') or session.get('user_role') or '').lower()
    if user_role == 'admin':
        return False
    return check_assigned_counselor_access(client_id)


def check_assigned_counselor_access(client_id):
    """
    Strict clinical caseload authorization:
    Requires that the counselor is EXPLICITLY assigned to the client, either through
    a triage case they accepted (not archived) or an upcoming appointment both sides
    agreed to (Scheduled / Confirmed). Past sessions do not grant access on their own.
    Pending requests and invitations ('Pending Counselor' / 'Pending Client') do NOT
    grant access, so a counselor cannot reach a client's records just by booking
    or being requested. An archived triage case no longer grants access.
    Used for consultation chat, clinical progress notes, and private consultations.
    """
    if not client_id:
        return False
    user_role = (session.get('role') or session.get('user_role') or '').lower()
    if user_role == 'admin':
        return True
    if user_role == 'client':
        return session.get('client_id') == client_id
    if user_role == 'counselor':
        counselor_id = session.get('counselor_id')
        if not counselor_id:
            return False
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute(f"""
                    SELECT 1 FROM Appointment
                    WHERE client_id = %s AND counselor_id = %s
                      AND appoint_status IN ('Scheduled', 'Confirmed')
                      AND {UPCOMING_SESSION_SQL}
                    UNION
                    SELECT 1 FROM TriageRecord
                    WHERE client_id = %s AND counselor_id = %s
                      AND triage_status NOT IN {CLOSED_TRIAGE_SQL}
                """, (client_id, counselor_id, client_id, counselor_id))
                allowed = cur.fetchone() is not None
            return allowed
        except Exception as e:
            logger.warning(f"Error checking assigned counselor access: {e}")
            return False
        finally:
            conn.close()
    return False


def check_client_access(client_id, allow_unassigned_intake=False):
    """
    Object-level authorization for client records.
    - If allow_unassigned_intake=False (default): strictly requires assigned counselor, client self, or admin.
    - If allow_unassigned_intake=True (intake queue only): permits counselors to review pending unassigned intakes.
    """
    if not client_id:
        return False
    user_role = (session.get('role') or session.get('user_role') or '').lower()
    if user_role == 'admin':
        return True
    if user_role == 'client':
        return session.get('client_id') == client_id
    if user_role == 'counselor':
        if not allow_unassigned_intake:
            return check_assigned_counselor_access(client_id)
        counselor_id = session.get('counselor_id')
        if not counselor_id:
            return False
        conn = get_db()
        try:
            with conn.cursor() as cur:
                # A pending request to this counselor, an upcoming session, their own open case,
                # or an unassigned intake waiting in the shared queue (unless the client moved away
                # from this counselor: see client_left_counselor)
                cur.execute(f"""
                    SELECT 1 FROM Appointment
                    WHERE client_id = %s AND counselor_id = %s
                      AND (appoint_status = 'Pending Counselor'
                           OR (appoint_status IN ('Scheduled', 'Confirmed', 'Pending Client') AND {UPCOMING_SESSION_SQL}))
                    UNION
                    SELECT 1 FROM TriageRecord
                    WHERE client_id = %s
                      AND ((counselor_id = %s AND triage_status NOT IN {CLOSED_TRIAGE_SQL})
                           OR (counselor_id IS NULL AND triage_status IN ('Pending', 'Pending Validation')
                               AND NOT EXISTS (SELECT 1 FROM TriageRecord tx
                                               WHERE tx.client_id = %s AND tx.counselor_id = %s
                                                 AND tx.triage_status = 'Transferred')))
                """, (client_id, counselor_id, client_id, counselor_id, client_id, counselor_id))
                allowed = cur.fetchone() is not None
            return allowed
        except Exception as e:
            logger.warning(f"Error checking client access with intake: {e}")
            return False
        finally:
            conn.close()
    return False


# Opening a record again within this time counts as the same visit
RECORD_VISIT_MINUTES = 30


def log_record_access(client_id):
    """
    Records in RecordAccessLog that the signed-in counselor or administrator opened this client's record: who, on what
    basis, and when the visit began and was last active. The record page and every list on it call this; within
    RECORD_VISIT_MINUTES they are one visit, so a page that loads five lists makes one entry. Clients reading their own
    record are not logged, and neither is the triage queue, which lists cases without opening one. A failure is written
    to the server log and does not close the record to someone helping a client.
    """
    role = (session.get('role') or '').lower()
    if role not in ('counselor', 'admin') or not client_id:
        return
    basis = ('Administrator' if role == 'admin'
             else 'Assigned counselor' if check_assigned_counselor_access(client_id)
             else 'Reviewing an intake or request')
    try:
        with db_transaction() as (_, cur):
            cur.execute("""
                SELECT access_id FROM RecordAccessLog
                WHERE client_id = %s AND user_id = %s AND access_basis = %s
                  AND access_last_at >= NOW() - INTERVAL %s MINUTE
                ORDER BY access_id DESC LIMIT 1
            """, (client_id, session.get('user_id'), basis, RECORD_VISIT_MINUTES))
            visit = cur.fetchone()
            if visit:
                cur.execute("UPDATE RecordAccessLog SET access_last_at = NOW() WHERE access_id = %s", (visit['access_id'],))
            else:
                cur.execute("INSERT INTO RecordAccessLog (client_id, user_id, access_basis) VALUES (%s, %s, %s)",
                            (client_id, session.get('user_id'), basis))
    except Exception as e:
        logger.exception(f"Could not log access to the record of client_id={client_id}: {e}")


def check_appointment_access(appoint_id):
    """
    Verifies that the authenticated user owns or is assigned to the appointment.
    """
    user_role = (session.get('role') or session.get('user_role') or '').lower()
    if user_role == 'admin':
        return True
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT client_id, counselor_id FROM Appointment WHERE appoint_id = %s", (appoint_id,))
            row = cur.fetchone()
        if not row:
            return False
        if user_role == 'client':
            return session.get('client_id') == row['client_id']
        if user_role == 'counselor':
            return session.get('counselor_id') == row['counselor_id']
        return False
    except Exception as e:
        logger.warning(f"Error checking appointment access: {e}")
        return False
    finally:
        conn.close()


def perform_live_system_probe():
    """
    Runs real diagnostics: a DB round-trip and one AI inference, both timed.
    API latency is the mean of the most recent real request durations; if no
    request has been timed yet it is reported as None (not measured).
    Every probe that can reach the database is stored in SystemHealthLog.
    """
    db_latency = None
    db_status = 'Operational'
    conn = None
    try:
        t0 = time.perf_counter()
        conn = get_db()
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        db_latency = round((time.perf_counter() - t0) * 1000, 2)
    except Exception:
        db_status = 'Degraded'
        if conn is not None:
            conn.close()
            conn = None

    # AI engine: 'Degraded' when the DistilBERT model is not loaded (only crisis and warning wording is checked)
    model_loaded = risk_analyzer_model.model is not None and risk_analyzer_model.tokenizer is not None
    ai_latency = None
    ai_status = 'Operational' if model_loaded else 'Degraded'
    try:
        t1 = time.perf_counter()
        risk_analyzer_model.analyze_journal("Live system health diagnostic ping.")
        ai_latency = round((time.perf_counter() - t1) * 1000, 2)
    except Exception:
        ai_status = 'Degraded'

    api_latency = None
    if _RECENT_API_LATENCIES:
        samples = list(_RECENT_API_LATENCIES)
        api_latency = round(sum(samples) / len(samples), 2)

    overall_status = 'Operational' if (db_status == 'Operational' and ai_status == 'Operational') else 'Degraded'

    if conn is not None:
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO SystemHealthLog (db_latency_ms, ai_latency_ms, api_latency_ms, status_text)
                    VALUES (%s, %s, %s, %s)
                """, (db_latency, ai_latency, api_latency, overall_status))
            conn.commit()
        except Exception as e:
            logger.warning(f"Could not store health probe: {e}")
        finally:
            conn.close()

    return {
        "db_latency_ms": db_latency,
        "ai_latency_ms": ai_latency,
        "api_latency_ms": api_latency,
        "db_status": db_status,
        "ai_status": ai_status,
        "ai_model_loaded": model_loaded,
        "overall_status": overall_status,
        "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    }
