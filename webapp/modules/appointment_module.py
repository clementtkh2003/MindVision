import re
import logging
from flask import Blueprint, request, jsonify, render_template, redirect, url_for, session
from datetime import date as date_cls, datetime, timedelta
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    check_appointment_access, check_assigned_counselor_access, encrypt_text,
    FEEDBACK_ELIGIBLE_SQL, UPCOMING_SESSION_SQL, CLOSED_TRIAGE_SQL, log_triage_event,
    MEETING_TYPES, DEFAULT_MEETING_TYPE, session_timing, time_str, counselor_leave
)

logger = logging.getLogger('MindVision.Appointment')
appointment_bp = Blueprint('appointment_module', __name__)

DEFAULT_APPOINTMENT_DURATION_MINUTES = 50
_TIME_RE = re.compile(r'^([01]?\d|2[0-3]):[0-5]\d(:[0-5]\d)?$')
RESCHEDULABLE_STATUSES = {'Pending Client', 'Pending Counselor', 'Scheduled', 'Confirmed'}
SESSION_OUTCOMES = {'Completed', 'No-show'}

# A request or invitation that was never answered before its start time can no longer be
# accepted; it becomes 'Expired' (no longer blocks slots or gives record access).
EXPIRED_REQUEST_SQL = """
    appoint_status IN ('Pending Client', 'Pending Counselor')
    AND appoint_date IS NOT NULL
    AND TIMESTAMP(appoint_date, COALESCE(appoint_start_time, '00:00:00')) <= NOW()
"""


def _expire_stale_requests(cur, client_id=None, counselor_id=None):
    """Marks unanswered requests/invitations whose time has passed as Expired."""
    sql = f"UPDATE Appointment SET appoint_status = 'Expired' WHERE {EXPIRED_REQUEST_SQL}"
    params = []
    if client_id is not None:
        sql += " AND client_id = %s"
        params.append(client_id)
    if counselor_id is not None:
        sql += " AND counselor_id = %s"
        params.append(counselor_id)
    cur.execute(sql, params)

# A session that was agreed and has already started, so the counselor can record how it went
NEEDS_OUTCOME_SQL = """
    a.appoint_status IN ('Scheduled', 'Confirmed')
    AND a.appoint_date IS NOT NULL
    AND TIMESTAMP(a.appoint_date, COALESCE(a.appoint_start_time, '00:00:00')) <= NOW()
"""
# A request, invitation or agreed session that has not started: it can still be cancelled or rescheduled
CAN_CHANGE_SQL = """
    a.appoint_status IN ('Pending Client', 'Pending Counselor', 'Scheduled', 'Confirmed')
    AND NOT (a.appoint_date IS NOT NULL AND
             TIMESTAMP(a.appoint_date, COALESCE(a.appoint_start_time, '00:00:00')) <= NOW())
"""
VALID_RESPONSES = {'Accept', 'Decline'}


def _client_account_active(cur, client_id):
    """Suspended or deactivated clients cannot be offered or accept new sessions."""
    cur.execute("""
        SELECT IFNULL(u.user_account_status, 'Active') AS account_status
        FROM Client c JOIN User u ON u.user_id = c.user_id WHERE c.client_id = %s
    """, (client_id,))
    row = cur.fetchone()
    return bool(row) and row['account_status'] == 'Active'


def _counselor_account_active(cur, counselor_id):
    """A suspended or deactivated counselor cannot sign in, so no session can be booked or moved with them."""
    cur.execute("""
        SELECT IFNULL(u.user_account_status, 'Active') AS account_status
        FROM Counselor c JOIN User u ON u.user_id = c.user_id WHERE c.counselor_id = %s
    """, (counselor_id,))
    row = cur.fetchone()
    return bool(row) and row['account_status'] == 'Active'


def _validate_date_time(date_str, time_str):
    """Validates date format (YYYY-MM-DD) and time format (HH:MM or HH:MM:SS)."""
    if not date_str or not time_str:
        return False, "Date and time are required."
    # Strict HH:MM or HH:MM:SS so later formatting can never fail on stray characters
    if not _TIME_RE.match(str(time_str).strip()):
        return False, "Invalid time format. Use HH:MM."
    clean_time = ':'.join(str(time_str).strip().split(':')[:2])
    try:
        dt = datetime.strptime(f"{str(date_str).strip()} {clean_time}", "%Y-%m-%d %H:%M")
        if dt < datetime.now() - timedelta(minutes=15):
            return False, "Appointment date and time cannot be in the past."
        return True, None
    except ValueError:
        return False, "Invalid date (YYYY-MM-DD) or time (HH:MM) format."


def _format_time_str(time_str):
    """Formats time string into standardized 'HH:MM:SS' format."""
    parts = str(time_str).strip().split(':')
    hours = int(parts[0])
    minutes = int(parts[1]) if len(parts) > 1 else 0
    seconds = int(parts[2]) if len(parts) > 2 else 0
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


MIN_APPOINTMENT_DURATION_MINUTES = 15
MAX_APPOINTMENT_DURATION_MINUTES = 180


def _parse_duration(data, start_time_fmt):
    """Validates the optional duration_minutes field. Returns (minutes, error_message)."""
    raw = data.get('duration_minutes')
    if raw is None or raw == '':
        minutes = DEFAULT_APPOINTMENT_DURATION_MINUTES
    else:
        if isinstance(raw, bool):
            return None, 'duration_minutes must be a whole number of minutes.'
        try:
            minutes = int(str(raw).strip())
        except (TypeError, ValueError):
            return None, 'duration_minutes must be a whole number of minutes.'
    if not MIN_APPOINTMENT_DURATION_MINUTES <= minutes <= MAX_APPOINTMENT_DURATION_MINUTES:
        return None, (f'Appointment length must be between {MIN_APPOINTMENT_DURATION_MINUTES} '
                      f'and {MAX_APPOINTMENT_DURATION_MINUTES} minutes.')
    hours, mins = (int(x) for x in start_time_fmt.split(':')[:2])
    if hours * 60 + mins + minutes > 24 * 60:
        return None, 'The appointment must end on the same day.'
    return minutes, None



def _parse_meeting_type(data):
    """How the session is held: 'Video call', 'Chat' or 'In person'. Missing means a video call. Returns (type, error)."""
    kind = data.get('meeting_type')
    if kind in (None, ''):
        return DEFAULT_MEETING_TYPE, None
    if kind not in MEETING_TYPES:
        return None, 'meeting_type must be one of: ' + ', '.join(MEETING_TYPES) + '.'
    return kind, None


def _meeting_phrase(kind):
    return {'Video call': 'a video call', 'Chat': 'a chat session', 'In person': 'an in-person session'}.get(kind, 'a session')

def _calculate_end_time(start_time_str, duration_minutes=DEFAULT_APPOINTMENT_DURATION_MINUTES):
    """Calculates appointment end time (HH:MM:SS) from start time and duration."""
    parts = str(start_time_str).strip().split(':')
    hours = int(parts[0])
    minutes = int(parts[1]) if len(parts) > 1 else 0
    start_dt = datetime(2000, 1, 1, hours, minutes)
    end_dt = start_dt + timedelta(minutes=int(duration_minutes))
    return end_dt.strftime("%H:%M:%S")


def _check_appointment_conflict(cur, counselor_id, client_id, appoint_date, start_time, end_time, exclude_appoint_id=None):
    """
    Checks for overlapping active appointments for both the counselor and the client.
    Active statuses: 'Scheduled', 'Pending Client', 'Pending Counselor', 'Confirmed'.
    Interval overlap condition: start_1 < end_2 AND end_1 > start_2.
    For legacy records with NULL end time, defaults duration to 50 minutes using ADDTIME.
    Uses FOR UPDATE locking on conflicting rows to ensure concurrency safety.
    Returns: (is_available: bool, conflict_message: str or None)
    """
    query = """
        SELECT appoint_id, client_id, counselor_id, appoint_status,
               appoint_start_time,
               IFNULL(appoint_end_time, ADDTIME(appoint_start_time, '00:50:00')) as calculated_end_time
        FROM Appointment
        WHERE appoint_date = %s
          AND (counselor_id = %s OR client_id = %s)
          AND appoint_status IN ('Scheduled', 'Pending Client', 'Pending Counselor', 'Confirmed')
          AND appoint_start_time < %s
          AND IFNULL(appoint_end_time, ADDTIME(appoint_start_time, '00:50:00')) > %s
    """
    params = [appoint_date, counselor_id, client_id, end_time, start_time]
    if exclude_appoint_id:
        query += " AND appoint_id != %s"
        params.append(exclude_appoint_id)
    query += " FOR UPDATE"

    cur.execute(query, tuple(params))
    conflicts = cur.fetchall()
    if not conflicts:
        return True, None

    for conf in conflicts:
        if conf['counselor_id'] == counselor_id:
            return False, "The counselor already has a conflicting appointment booked during this time slot."
        if conf['client_id'] == client_id:
            return False, "You already have another appointment scheduled during this time slot."

    return False, "The requested appointment time slot conflicts with an existing booking."


# Start times a client can pick when booking (design B of static/design_samples/booking_busy_times_designs.html,
# since 20 Dec 2026): every 30 minutes within the counselor's working hours, sessions of
# DEFAULT_APPOINTMENT_DURATION_MINUTES. A counselor who has not set working hours is offered every day within
# DEFAULT_HOURS, which gives 09:00 to 17:30, and a client may still ask them for any other time. Counselors arranging
# a session may pick any time.
BOOKING_SLOT_STEP = 30
DEFAULT_HOURS = (9 * 60, 18 * 60 + 30)
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')


def _minutes(value):
    """'HH:MM[:SS]' or a TIME timedelta -> minutes after midnight."""
    h, m = (int(x) for x in time_str(value).split(':')[:2])
    return h * 60 + m


def _clock(minutes):
    return f'{minutes // 60:02d}:{minutes % 60:02d}'


def _parse_date(value):
    """'YYYY-MM-DD' -> date, or None."""
    try:
        return datetime.strptime(str(value or '').strip(), '%Y-%m-%d').date()
    except ValueError:
        return None


def _working_hours(cur, counselor_id):
    """{weekday: (start, end)} in minutes after midnight, Monday = 0. Empty when the counselor has not set any."""
    cur.execute("SELECT hours_weekday, hours_start, hours_end FROM CounselorHours WHERE counselor_id = %s", (counselor_id,))
    return {r['hours_weekday']: (_minutes(r['hours_start']), _minutes(r['hours_end'])) for r in cur.fetchall()}


def _outside_working_time(cur, counselor_id, day, start_time, end_time):
    """Why a client cannot ask for this time: the counselor is on leave or does not work then. None when they can."""
    leave = counselor_leave(cur, counselor_id, day)
    if leave:
        return (f"This counselor is away until {leave['leave_end_date']:%d %b %Y}. "
                'Please choose a later date or another counselor.')
    hours = _working_hours(cur, counselor_id)
    if not hours:
        return None
    weekday = _parse_date(day).weekday()
    if weekday not in hours:
        return f'This counselor does not work on {WEEKDAYS[weekday]}s. Please choose another date.'
    first, last = hours[weekday]
    if _minutes(start_time) < first or _minutes(end_time) > last:
        return (f'This counselor works from {_clock(first)} to {_clock(last)} on {WEEKDAYS[weekday]}s. '
                'Please choose a time within those hours.')
    return None


@appointment_bp.route('/api/counselor/<int:counselor_id>/busy', methods=['GET'])
@roles_required('client')
def counselor_busy_times(counselor_id):
    """When the counselor (or the signed-in client) is taken on a date, and which start times are free.

    Taken = the same sessions the clash check counts (agreed ones and requests still waiting). The counselor's
    sessions carry no client name or id, only their times; the client's own sessions with anyone are 'yours'.
    On a day the counselor is on leave or does not work, 'closed' says which ('leave' or 'off') and there are no slots."""
    client_id = session.get('client_id')
    day = (request.args.get('date') or '').strip()
    moving = request.args.get('moving', type=int) or 0  # the client's own session being rescheduled, not counted
    day_date = _parse_date(day)
    if not day_date:
        return jsonify({'error': 'date must be YYYY-MM-DD.'}), 400
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT counselor_id FROM Counselor WHERE counselor_id = %s", (counselor_id,))
            if not cur.fetchone():
                return jsonify({'error': 'Counselor not found.'}), 404
            cur.execute("""
                SELECT client_id, appoint_start_time,
                       IFNULL(appoint_end_time, ADDTIME(appoint_start_time, '00:50:00')) AS end_time
                FROM Appointment
                WHERE appoint_date = %s AND (counselor_id = %s OR client_id = %s)
                  AND appoint_status IN ('Scheduled', 'Pending Client', 'Pending Counselor', 'Confirmed')
                  AND NOT (appoint_id = %s AND client_id = %s)
                ORDER BY appoint_start_time
            """, (day, counselor_id, client_id, moving, client_id))
            rows = cur.fetchall()
            leave = counselor_leave(cur, counselor_id, day)
            hours = _working_hours(cur, counselor_id)
    finally:
        conn.close()

    busy = [{'start': time_str(r['appoint_start_time'])[:5], 'end': time_str(r['end_time'])[:5],
             'whose': 'yours' if r['client_id'] == client_id else 'counselor'} for r in rows]
    now = datetime.now()
    now_minutes = now.hour * 60 + now.minute if day_date == now.date() else (-1 if day_date > now.date() else 24 * 60)
    closed = 'leave' if leave else 'off' if hours and day_date.weekday() not in hours else None
    first, last = hours.get(day_date.weekday(), DEFAULT_HOURS)
    slots = []
    for start in range(first, last - DEFAULT_APPOINTMENT_DURATION_MINUTES + 1, BOOKING_SLOT_STEP) if not closed else ():
        end = start + DEFAULT_APPOINTMENT_DURATION_MINUTES
        clash = [b for b in busy if start < _minutes(b['end']) and end > _minutes(b['start'])]
        reason = ('past' if start < now_minutes
                  else 'yours' if any(b['whose'] == 'yours' for b in clash)
                  else 'booked' if clash else None)
        slots.append({'time': _clock(start), 'free': reason is None, 'reason': reason})
    return jsonify({'date': day, 'session_minutes': DEFAULT_APPOINTMENT_DURATION_MINUTES, 'busy': busy, 'slots': slots,
                    'closed': closed, 'away_until': str(leave['leave_end_date']) if leave else None,
                    # Only when the counselor has set hours: a time outside them would be refused
                    'hours': {'start': _clock(first), 'end': _clock(last)} if hours and not closed else None})


# ---------------------------------------------------------------- the counselor's working hours and leave

def _sessions_to_move(cur, counselor_id, doubtful):
    """
    The counselor's requested, offered and agreed sessions that have not started and for which doubtful(row) is true,
    for the counselor to move: saving hours or leave never changes a session by itself.
    """
    cur.execute(f"""
        SELECT a.appoint_id, a.client_id, a.appoint_date, a.appoint_start_time, a.appoint_status, u.user_full_name AS client_name,
               IFNULL(a.appoint_end_time, ADDTIME(a.appoint_start_time, '00:50:00')) AS end_time
        FROM Appointment a JOIN Client c ON c.client_id = a.client_id JOIN User u ON u.user_id = c.user_id
        WHERE a.counselor_id = %s AND a.appoint_date IS NOT NULL AND a.appoint_start_time IS NOT NULL AND {CAN_CHANGE_SQL}
        ORDER BY a.appoint_date, a.appoint_start_time
    """, (counselor_id,))
    return [{'appoint_id': r['appoint_id'], 'client_id': r['client_id'], 'client_name': r['client_name'],
             'date': str(r['appoint_date']), 'time': time_str(r['appoint_start_time'])[:5], 'status': r['appoint_status']}
            for r in cur.fetchall() if doubtful(r)]


@appointment_bp.route('/api/counselor/schedule', methods=['GET'])
@roles_required('counselor')
def counselor_schedule():
    """
    The signed-in counselor's own working hours (empty when not set), leave that has not ended, and the sessions that
    fall in that leave ('sessions'), which the counselor still has to move.
    """
    counselor_id = session.get('counselor_id')
    conn = get_db()
    try:
        with conn.cursor() as cur:
            hours = _working_hours(cur, counselor_id)
            cur.execute("""
                SELECT leave_id, leave_start_date, leave_end_date, leave_note, leave_start_date <= CURDATE() AS started
                FROM CounselorLeave WHERE counselor_id = %s AND leave_end_date >= CURDATE()
                ORDER BY leave_start_date
            """, (counselor_id,))
            leave = [{'leave_id': r['leave_id'], 'start_date': str(r['leave_start_date']),
                      'end_date': str(r['leave_end_date']), 'note': r['leave_note'] or '', 'started': bool(r['started'])}
                     for r in cur.fetchall()]
            sessions = _sessions_to_move(cur, counselor_id, lambda row: any(
                period['start_date'] <= str(row['appoint_date']) <= period['end_date'] for period in leave))
        return jsonify({'status': 'success', 'leave': leave, 'sessions': sessions,
                        'hours': [{'weekday': d, 'day': WEEKDAYS[d], 'start': _clock(s), 'end': _clock(e)}
                                  for d, (s, e) in sorted(hours.items())]})
    finally:
        conn.close()


@appointment_bp.route('/api/counselor/hours', methods=['POST'])
@roles_required('counselor')
def save_working_hours():
    """Replaces the counselor's working week: 'hours' is a list of {'weekday': 0 (Monday) to 6, 'start', 'end'}."""
    counselor_id = session.get('counselor_id')
    days = (request.get_json(silent=True) or {}).get('hours')
    if not isinstance(days, list) or not days:
        return jsonify({'error': 'Choose at least one working day. To stop bookings for a while, add leave instead.'}), 400
    week = {}
    for day in days:
        weekday = day.get('weekday') if isinstance(day, dict) else None
        if isinstance(weekday, bool) or not isinstance(weekday, int) or not 0 <= weekday <= 6 or weekday in week:
            return jsonify({'error': 'Each day must be given once, as a weekday from 0 (Monday) to 6 (Sunday).'}), 400
        start, end = day.get('start'), day.get('end')
        if not all(isinstance(t, str) and _TIME_RE.match(t.strip()) for t in (start, end)):
            return jsonify({'error': f'Enter the start and end of {WEEKDAYS[weekday]} as HH:MM.'}), 400
        first, last = _minutes(start.strip()), _minutes(end.strip())
        if last - first < DEFAULT_APPOINTMENT_DURATION_MINUTES:
            return jsonify({'error': f'{WEEKDAYS[weekday]} must be long enough for one session '
                                     f'({DEFAULT_APPOINTMENT_DURATION_MINUTES} minutes).'}), 400
        week[weekday] = (first, last)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT counselor_id FROM Counselor WHERE counselor_id = %s FOR UPDATE", (counselor_id,))
            cur.execute("DELETE FROM CounselorHours WHERE counselor_id = %s", (counselor_id,))
            cur.executemany("INSERT INTO CounselorHours (counselor_id, hours_weekday, hours_start, hours_end) VALUES (%s, %s, %s, %s)",
                            [(counselor_id, d, _clock(s), _clock(e)) for d, (s, e) in week.items()])

            def outside(row):
                first, last = week.get(row['appoint_date'].weekday(), (0, 0))
                return _minutes(row['appoint_start_time']) < first or _minutes(row['end_time']) > last
            sessions = _sessions_to_move(cur, counselor_id, outside)
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Working hours saved.', 'sessions': sessions})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error saving working hours for counselor_id={counselor_id}: {e}")
        return jsonify({'error': 'Your working hours could not be saved.'}), 500
    finally:
        conn.close()


@appointment_bp.route('/api/counselor/leave', methods=['POST'])
@roles_required('counselor')
def add_leave():
    """
    Adds days off. Clients cannot book them, and new triage cases go to the shared intake queue meanwhile
    (counselor_leave in common.py). Sessions already in that period are returned for the counselor to move.
    """
    counselor_id = session.get('counselor_id')
    data = request.get_json(silent=True) or {}
    first, last = _parse_date(data.get('start_date')), _parse_date(data.get('end_date'))
    note = (data.get('note') or '').strip()
    if not first or not last:
        return jsonify({'error': 'Enter the first and last day of your leave.'}), 400
    if first < date_cls.today():
        return jsonify({'error': 'The first day of your leave cannot be in the past.'}), 400
    if last < first:
        return jsonify({'error': 'The last day cannot be before the first day.'}), 400
    if (last - first).days >= 366:
        return jsonify({'error': 'Leave can be at most one year long.'}), 400
    if len(note) > 255:
        return jsonify({'error': 'The note can be at most 255 characters long.'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT counselor_id FROM Counselor WHERE counselor_id = %s FOR UPDATE", (counselor_id,))
            cur.execute("""
                SELECT leave_start_date, leave_end_date FROM CounselorLeave
                WHERE counselor_id = %s AND leave_start_date <= %s AND leave_end_date >= %s LIMIT 1
            """, (counselor_id, last, first))
            other = cur.fetchone()
            if other:
                return jsonify({'error': f"You already have leave from {other['leave_start_date']} to {other['leave_end_date']}. "
                                         'Remove it first to change it.'}), 409
            cur.execute("INSERT INTO CounselorLeave (counselor_id, leave_start_date, leave_end_date, leave_note) VALUES (%s, %s, %s, %s)",
                        (counselor_id, first, last, note or None))
            leave_id = cur.lastrowid
            sessions = _sessions_to_move(cur, counselor_id, lambda row: first <= row['appoint_date'] <= last)
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Leave added.', 'leave_id': leave_id, 'sessions': sessions})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error adding leave for counselor_id={counselor_id}: {e}")
        return jsonify({'error': 'Your leave could not be saved.'}), 500
    finally:
        conn.close()


@appointment_bp.route('/api/counselor/leave/<int:leave_id>/delete', methods=['POST', 'DELETE'])
@roles_required('counselor')
def remove_leave(leave_id):
    """Removes leave that has not ended, for example to come back early. Past leave stays on record."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM CounselorLeave WHERE leave_id = %s AND counselor_id = %s AND leave_end_date >= CURDATE()",
                        (leave_id, session.get('counselor_id')))
            removed = cur.rowcount
        conn.commit()
        if not removed:
            return jsonify({'error': 'This leave was not found or has already ended.'}), 404
        return jsonify({'status': 'success', 'message': 'Leave removed.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error removing leave_id={leave_id}: {e}")
        return jsonify({'error': 'The leave could not be removed.'}), 500
    finally:
        conn.close()


# ==========================================
# 5. AI APPOINTMENT MATCHING & SCHEDULING
# ==========================================

@appointment_bp.route('/api/matching/recommend/<int:client_id>', methods=['GET'])
@login_required
def recommend_counselor_match(client_id):
    if not check_client_access(client_id):
        return jsonify({'error': 'Unauthorized'}), 403
        
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (client_id,))
            c_row = cur.fetchone()
            risk_level = c_row['client_risk_level'] if c_row else 'Moderate'
            
            cur.execute(f"""
                SELECT c.counselor_id, u.user_full_name, c.counselor_specialization, 
                       c.counselor_years_experience, c.counselor_availability_status, c.counselor_bio,
                       (SELECT COUNT(*) FROM Appointment a WHERE a.counselor_id = c.counselor_id
                          AND a.appoint_status IN ('Scheduled', 'Confirmed')
                          AND {UPCOMING_SESSION_SQL}) as active_caseload
                FROM Counselor c
                JOIN User u ON c.user_id = u.user_id
                WHERE c.counselor_availability_status = 'Available'
                  AND IFNULL(u.user_account_status, 'Active') = 'Active'
            """)
            counselors = cur.fetchall()
            
        # Rule-based points score (0-100), not a machine-learning prediction or a probability.
        # Each part is returned in 'match_reasons' so the ranking can be explained.
        ranked = []
        for couns in counselors:
            reasons = []
            spec = (couns['counselor_specialization'] or '').lower()
            spec_points = 40 if any(term in spec for term in ['cbt', 'trauma', 'anxiety', 'depression', 'clinical']) else 0
            reasons.append(f"Specialisation relevant to anxiety/depression: +{spec_points}" if spec_points
                           else "Specialisation not matched to anxiety/depression: +0")

            years = couns['counselor_years_experience']
            if years is None:
                exp_points = 0
                reasons.append("Years of experience not listed: +0")
            else:
                # Experience counts double for clients currently rated Moderate or Severe
                per_year = 6 if risk_level in ['Moderate', 'Severe'] else 3
                exp_points = min(30, int(years) * per_year)
                reasons.append(f"{years} years of experience: +{exp_points}")

            caseload = int(couns['active_caseload'] or 0)
            load_points = max(0, 30 - caseload * 6)
            reasons.append(f"{caseload} upcoming sessions (availability): +{load_points}")

            c_dict = dict(couns)
            c_dict['match_score'] = spec_points + exp_points + load_points
            c_dict['match_reasons'] = reasons
            ranked.append(c_dict)
            
        ranked.sort(key=lambda x: x['match_score'], reverse=True)
        # The client's level weights the ranking but is not sent: clients never see their triage level
        return jsonify({'status': 'success', 'recommendations': ranked})
    finally:
        conn.close()


@appointment_bp.route('/api/matching/request', methods=['POST'])
@roles_required('client')
def request_counselor_match():
    client_id = session.get('client_id')
    if not client_id:
        return jsonify({'error': 'Client profile not found.'}), 400
        
    data = request.get_json(silent=True) or {}
    counselor_id = data.get('counselor_id')
    preferred_date = data.get('date', (datetime.now() + timedelta(days=2)).strftime('%Y-%m-%d'))
    preferred_time = data.get('time', '10:00')

    if not counselor_id:
        return jsonify({'error': 'counselor_id is required.'}), 400
    meeting_type, mt_err = _parse_meeting_type(data)
    if mt_err:
        return jsonify({'error': mt_err}), 400

    valid_dt, dt_err = _validate_date_time(preferred_date, preferred_time)
    if not valid_dt:
        return jsonify({'error': dt_err}), 400

    start_time_fmt = _format_time_str(preferred_time)
    duration_minutes, dur_err = _parse_duration(data, start_time_fmt)
    if dur_err:
        return jsonify({'error': dur_err}), 400
    end_time_fmt = _calculate_end_time(start_time_fmt, duration_minutes)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # 1. Lock counselor and client rows to prevent concurrent overlapping bookings
            cur.execute("SELECT user_id FROM Counselor WHERE counselor_id = %s FOR UPDATE", (counselor_id,))
            couns_user = cur.fetchone()
            if not couns_user:
                return jsonify({'error': 'Selected counselor profile does not exist.'}), 404
            if not _counselor_account_active(cur, counselor_id):
                return jsonify({'error': 'This counselor is not taking sessions at the moment. Please choose another counselor.'}), 409

            cur.execute("SELECT client_id FROM Client WHERE client_id = %s FOR UPDATE", (client_id,))
            not_working = _outside_working_time(cur, counselor_id, preferred_date, start_time_fmt, end_time_fmt)
            if not_working:
                return jsonify({'error': not_working}), 409

            # 2. Check for overlapping active appointments for counselor or client
            available, conflict_err = _check_appointment_conflict(
                cur, counselor_id, client_id, preferred_date, start_time_fmt, end_time_fmt
            )
            if not available:
                return jsonify({'error': conflict_err}), 409

            # 3. Insert appointment with calculated end time
            cur.execute("""
                INSERT INTO Appointment (client_id, counselor_id, appoint_date, appoint_start_time, appoint_end_time,
                                         appoint_type, appoint_status)
                VALUES (%s, %s, %s, %s, %s, %s, 'Pending Counselor')
            """, (client_id, counselor_id, preferred_date, start_time_fmt, end_time_fmt, meeting_type))
            
            # Notify Counselor
            cur.execute("""
                INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                VALUES (%s, 'New Appointment Request', %s, 'Appointment')
            """, (couns_user['user_id'],
                  f'A client has requested {_meeting_phrase(meeting_type)} on {preferred_date} at {start_time_fmt[:5]}. Accept or decline it from your appointments.'))
            
        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'Matching appointment request sent successfully.',
            'appoint_date': preferred_date,
            'appoint_start_time': start_time_fmt,
            'appoint_end_time': end_time_fmt,
            'meeting_type': meeting_type
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error requesting counselor match for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to submit appointment request.'}), 500
    finally:
        conn.close()


@appointment_bp.route('/api/counselor/appointments', methods=['GET'])
@roles_required('counselor', 'admin')
def get_counselor_appointments():
    if session.get('role') == 'admin' and request.args.get('counselor_id'):
        counselor_id = request.args.get('counselor_id')
    else:
        counselor_id = session.get('counselor_id')
        
    conn = get_db()
    try:
        with conn.cursor() as cur:
            _expire_stale_requests(cur, counselor_id=counselor_id)
            conn.commit()
            cur.execute(f"""
                SELECT a.*, u.user_full_name as client_name,
                       ({NEEDS_OUTCOME_SQL}) AS needs_outcome,
                       ({CAN_CHANGE_SQL}) AS can_cancel
                FROM Appointment a
                JOIN Client c ON a.client_id = c.client_id
                JOIN User u ON c.user_id = u.user_id
                WHERE a.counselor_id = %s AND a.appoint_status != 'Cancelled'
                  -- unanswered requests and invitations of suspended or deactivated clients cannot go ahead
                  AND NOT (a.appoint_status IN ('Pending Counselor', 'Pending Client')
                           AND IFNULL(u.user_account_status, 'Active') <> 'Active')
                ORDER BY a.appoint_date DESC, a.appoint_start_time DESC
            """, (counselor_id,))
            
            appointments = []
            for row in cur.fetchall():
                row_dict = session_timing(dict(row))
                if row_dict.get('appoint_start_time') is not None:
                    row_dict['appoint_start_time'] = time_str(row_dict['appoint_start_time'])
                if row_dict.get('appoint_end_time') is not None:
                    row_dict['appoint_end_time'] = time_str(row_dict['appoint_end_time'])
                if row_dict.get('appoint_date'):
                    row_dict['appoint_date'] = str(row_dict['appoint_date'])
                row_dict['needs_outcome'] = bool(row_dict.get('needs_outcome'))
                row_dict['can_cancel'] = bool(row_dict.get('can_cancel'))
                appointments.append(row_dict)

            # Only clients already in this counselor's caseload can be offered new sessions
            # (same rule as check_assigned_counselor_access)
            cur.execute(f"""
                SELECT c.client_id, u.user_full_name as client_name
                FROM Client c
                JOIN User u ON c.user_id = u.user_id
                WHERE (c.client_id IN (
                        SELECT client_id FROM Appointment
                        WHERE counselor_id = %s AND appoint_status IN ('Scheduled', 'Confirmed')
                          AND {UPCOMING_SESSION_SQL}
                    )
                   OR c.client_id IN (
                        SELECT client_id FROM TriageRecord
                        WHERE counselor_id = %s AND triage_status NOT IN {CLOSED_TRIAGE_SQL}
                    ))
                  AND IFNULL(u.user_account_status, 'Active') = 'Active'
                ORDER BY u.user_full_name
            """, (counselor_id, counselor_id))
            clients = [dict(row) for row in cur.fetchall()]
            
        return jsonify({'appointments': appointments, 'clients': clients})
    finally:
        conn.close()


@appointment_bp.route('/api/counselor/arrange_appointment', methods=['POST'])
@roles_required('counselor')
def arrange_appointment():
    data = request.get_json(silent=True) or {}
    counselor_id = session.get('counselor_id')
    client_id = data.get('client_id')
    date = data.get('date')
    time_val = data.get('time')

    if not client_id or not date or not time_val:
        return jsonify({'error': 'client_id, date, and time are required.'}), 400
    meeting_type, mt_err = _parse_meeting_type(data)
    if mt_err:
        return jsonify({'error': mt_err}), 400
        
    valid_dt, dt_err = _validate_date_time(date, time_val)
    if not valid_dt:
        return jsonify({'error': dt_err}), 400

    # Only clients already in this counselor's caseload (accepted case or agreed session).
    # Unassigned intakes must be accepted from the triage queue first.
    if not check_assigned_counselor_access(client_id):
        return jsonify({'error': 'Unauthorized: Accept this client case from the triage queue before arranging sessions.'}), 403

    start_time_fmt = _format_time_str(time_val)
    duration_minutes, dur_err = _parse_duration(data, start_time_fmt)
    if dur_err:
        return jsonify({'error': dur_err}), 400
    end_time_fmt = _calculate_end_time(start_time_fmt, duration_minutes)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # 1. Row locks on counselor and client to ensure strict serialization
            cur.execute("SELECT counselor_id FROM Counselor WHERE counselor_id = %s FOR UPDATE", (counselor_id,))
            cur.execute("SELECT client_id, user_id FROM Client WHERE client_id = %s FOR UPDATE", (client_id,))
            client_user = cur.fetchone()
            if not client_user:
                return jsonify({'error': 'Client profile does not exist.'}), 404
            if not _client_account_active(cur, client_id):
                return jsonify({'error': "This client's account is not active, so sessions cannot be arranged."}), 409

            # 2. Check for overlapping active appointments
            available, conflict_err = _check_appointment_conflict(
                cur, counselor_id, client_id, date, start_time_fmt, end_time_fmt
            )
            if not available:
                return jsonify({'error': conflict_err}), 409

            # 3. Insert appointment with start time and end time
            cur.execute("""
                INSERT INTO Appointment (client_id, counselor_id, appoint_date, appoint_start_time, appoint_end_time,
                                         appoint_type, appoint_status)
                VALUES (%s, %s, %s, %s, %s, %s, 'Pending Client')
            """, (client_id, counselor_id, date, start_time_fmt, end_time_fmt, meeting_type))
            
            # Notify client
            cur.execute("""
                INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                VALUES (%s, 'New Appointment Invitation', %s, 'Appointment')
            """, (client_user['user_id'], f'Your counselor arranged {_meeting_phrase(meeting_type)} for {date} at {start_time_fmt[:5]}.'))
                
        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'Appointment invitation sent to client.',
            'appoint_date': date,
            'appoint_start_time': start_time_fmt,
            'appoint_end_time': end_time_fmt,
            'meeting_type': meeting_type
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error arranging appointment for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to arrange appointment.'}), 500
    finally:
        conn.close()


@appointment_bp.route('/api/client/appointments', methods=['GET'])
@roles_required('client', 'admin')
def get_client_appointments():
    if session.get('role') == 'admin' and request.args.get('client_id'):
        client_id = request.args.get('client_id')
    else:
        client_id = session.get('client_id')
        
    conn = get_db()
    try:
        with conn.cursor() as cur:
            _expire_stale_requests(cur, client_id=client_id)
            conn.commit()
            cur.execute(f"""
                SELECT a.*, u.user_full_name as counselor_name,
                       ({FEEDBACK_ELIGIBLE_SQL}) AS feedback_eligible,
                       ({CAN_CHANGE_SQL}) AS can_cancel,
                       (SELECT f.feedback_id FROM Feedback f WHERE f.appoint_id = a.appoint_id AND f.client_id = a.client_id
                        ORDER BY f.feedback_id DESC LIMIT 1) AS feedback_id
                FROM Appointment a
                JOIN Counselor c ON a.counselor_id = c.counselor_id
                JOIN User u ON c.user_id = u.user_id
                WHERE a.client_id = %s AND (a.appoint_status IS NULL OR a.appoint_status != 'Cancelled')
                ORDER BY a.appoint_date ASC, a.appoint_start_time ASC
            """, (client_id,))
            
            appointments = []
            for row in cur.fetchall():
                row_dict = session_timing(dict(row))
                if row_dict.get('appoint_start_time') is not None:
                    row_dict['appoint_start_time'] = time_str(row_dict['appoint_start_time'])
                if row_dict.get('appoint_end_time') is not None:
                    row_dict['appoint_end_time'] = time_str(row_dict['appoint_end_time'])
                if row_dict.get('appoint_date'):
                    row_dict['appoint_date'] = str(row_dict['appoint_date'])
                row_dict['feedback_eligible'] = bool(row_dict.get('feedback_eligible'))
                row_dict['can_cancel'] = bool(row_dict.get('can_cancel'))
                appointments.append(row_dict)

            # The client's own ratings, so they can be read and edited from the past sessions list
            cur.execute("""
                SELECT feedback_id, feedback_rating, feedback_comment FROM Feedback WHERE client_id = %s
            """, (client_id,))
            ratings = {r['feedback_id']: r for r in cur.fetchall()}
            for row_dict in appointments:
                given = ratings.get(row_dict.pop('feedback_id', None))
                row_dict['feedback'] = ({'feedback_id': given['feedback_id'], 'rating': given['feedback_rating'],
                                         'comment': given['feedback_comment'] or ''} if given else None)

        return jsonify({'appointments': appointments})
    finally:
        conn.close()


@appointment_bp.route('/api/client/appointment_response/<int:appoint_id>', methods=['POST'])
@roles_required('client')
def respond_appointment(appoint_id):
    client_id = session.get('client_id')
    if not client_id:
        return jsonify({'error': 'Client profile not found.'}), 400
        
    data = request.get_json(silent=True) or {}
    response = data.get('response') # Strictly 'Accept' or 'Decline'
    
    if response not in VALID_RESPONSES:
        return jsonify({'error': 'Response must be strictly "Accept" or "Decline".'}), 400
        
    new_status = 'Scheduled' if response == 'Accept' else 'Declined'
    
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Verify appointment belongs to this client and is in Pending Client state
            cur.execute(f"""
                SELECT appoint_id, appoint_status, counselor_id, ({EXPIRED_REQUEST_SQL}) AS expired
                FROM Appointment
                WHERE appoint_id = %s AND client_id = %s
            """, (appoint_id, client_id))
            app_row = cur.fetchone()

            if not app_row:
                return jsonify({'error': 'Appointment not found or unauthorized.'}), 404

            if app_row['expired']:
                _expire_stale_requests(cur, client_id=client_id)
                conn.commit()
                return jsonify({'error': 'This invitation has expired because its time has passed. Please ask your counselor for a new time.'}), 409
                                
            if app_row['appoint_status'] != 'Pending Client':
                return jsonify({'error': f"Cannot respond: Appointment is already {app_row['appoint_status']}."}), 409
                
            if response == 'Accept':
                # Lock counselor and client, then verify no conflict before scheduling
                cur.execute("SELECT counselor_id FROM Counselor WHERE counselor_id = %s FOR UPDATE", (app_row['counselor_id'],))
                cur.execute("SELECT client_id FROM Client WHERE client_id = %s FOR UPDATE", (client_id,))
                
                # Fetch full appointment date and times
                cur.execute("SELECT appoint_date, appoint_start_time, appoint_end_time FROM Appointment WHERE appoint_id = %s", (appoint_id,))
                time_row = cur.fetchone()
                if time_row and time_row.get('appoint_date') and time_row.get('appoint_start_time'):
                    s_time = _format_time_str(time_row['appoint_start_time'])
                    e_time = _calculate_end_time(s_time) if not time_row.get('appoint_end_time') else _format_time_str(time_row['appoint_end_time'])
                    available, conflict_err = _check_appointment_conflict(
                        cur, app_row['counselor_id'], client_id, time_row['appoint_date'], s_time, e_time, exclude_appoint_id=appoint_id
                    )
                    if not available:
                        return jsonify({'error': conflict_err}), 409

            cur.execute("""
                UPDATE Appointment 
                SET appoint_status = %s 
                WHERE appoint_id = %s AND client_id = %s
            """, (new_status, appoint_id, client_id))
            
            # Notify counselor of decision
            cur.execute("SELECT user_id FROM Counselor WHERE counselor_id = %s", (app_row['counselor_id'],))
            couns_user = cur.fetchone()
            if couns_user:
                decision_text = "confirmed and scheduled" if new_status == 'Scheduled' else "declined"
                cur.execute("""
                    INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                    VALUES (%s, 'Appointment Response', %s, 'Appointment')
                """, (couns_user['user_id'], f'A client has {decision_text} the proposed consultation.'))

        conn.commit()
        return jsonify({'status': 'success', 'new_status': new_status})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error responding to appointment appoint_id={appoint_id}: {e}")
        return jsonify({'error': 'Failed to process appointment response.'}), 500
    finally:
        conn.close()


@appointment_bp.route('/api/counselor/appointment_response/<int:appoint_id>', methods=['POST'])
@roles_required('counselor')
def counselor_respond_appointment(appoint_id):
    """
    Counselor accepts or declines a client's session request (status 'Pending Counselor').
    Accepting schedules the session and adds the client to the counselor's caseload
    (assigns an open intake triage record, or records an accepted case link).
    """
    counselor_id = session.get('counselor_id')
    if not counselor_id:
        return jsonify({'error': 'Counselor profile not found.'}), 400

    data = request.get_json(silent=True) or {}
    response = data.get('response')
    if response not in VALID_RESPONSES:
        return jsonify({'error': 'Response must be strictly "Accept" or "Decline".'}), 400

    new_status = 'Scheduled' if response == 'Accept' else 'Declined'

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(f"""
                SELECT appoint_id, appoint_status, client_id, appoint_date, appoint_start_time, appoint_end_time,
                       ({EXPIRED_REQUEST_SQL}) AS expired
                FROM Appointment
                WHERE appoint_id = %s AND counselor_id = %s
                FOR UPDATE
            """, (appoint_id, counselor_id))
            app_row = cur.fetchone()
            if not app_row:
                return jsonify({'error': 'Appointment not found or unauthorized.'}), 404
            if app_row['expired']:
                _expire_stale_requests(cur, counselor_id=counselor_id)
                conn.commit()
                return jsonify({'error': 'This request has expired because its time has passed. The client can request a new time.'}), 409
            if app_row['appoint_status'] != 'Pending Counselor':
                return jsonify({'error': f"Cannot respond: Appointment is already {app_row['appoint_status']}."}), 409

            client_id = app_row['client_id']

            if response == 'Accept':
                if not _client_account_active(cur, client_id):
                    return jsonify({'error': "This client's account is not active, so the session cannot be accepted."}), 409
                cur.execute("SELECT counselor_id FROM Counselor WHERE counselor_id = %s FOR UPDATE", (counselor_id,))
                cur.execute("SELECT client_id FROM Client WHERE client_id = %s FOR UPDATE", (client_id,))
                if app_row.get('appoint_date') and app_row.get('appoint_start_time'):
                    s_time = _format_time_str(app_row['appoint_start_time'])
                    e_time = (_format_time_str(app_row['appoint_end_time']) if app_row.get('appoint_end_time')
                              else _calculate_end_time(s_time))
                    available, conflict_err = _check_appointment_conflict(
                        cur, counselor_id, client_id, app_row['appoint_date'], s_time, e_time,
                        exclude_appoint_id=appoint_id
                    )
                    if not available:
                        return jsonify({'error': conflict_err}), 409

                # Add the client to this counselor's caseload, unless they already have an open case
                # (closed ones, e.g. after the client changed counselor, do not count).
                cur.execute(f"""
                    SELECT 1 FROM TriageRecord
                    WHERE client_id = %s AND counselor_id = %s AND triage_status NOT IN {CLOSED_TRIAGE_SQL}
                    LIMIT 1
                """, (client_id, counselor_id))
                if not cur.fetchone():
                    cur.execute("""
                        SELECT triage_id FROM TriageRecord
                        WHERE client_id = %s AND counselor_id IS NULL
                          AND triage_status IN ('Pending', 'Pending Validation')
                        ORDER BY triage_id DESC LIMIT 1
                        FOR UPDATE
                    """, (client_id,))
                    intake = cur.fetchone()
                    if intake:
                        cur.execute("""
                            UPDATE TriageRecord
                            SET counselor_id = %s, triage_status = 'Accepted', triage_reviewed_at = NOW()
                            WHERE triage_id = %s
                        """, (counselor_id, intake['triage_id']))
                        accepted_triage_id = intake['triage_id']
                    else:
                        cur.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (client_id,))
                        risk_row = cur.fetchone() or {}
                        risk_level = risk_row.get('client_risk_level') or 'Minimal'
                        cur.execute("""
                            INSERT INTO TriageRecord (
                                client_id, counselor_id, triage_phase, triage_pre_vital_priority,
                                triage_priority, triage_notes, triage_status, triage_reviewed_at
                            ) VALUES (%s, %s, 'Phase 1: Pre-Vital', %s, %s, %s, 'Accepted', NOW())
                        """, (client_id, counselor_id, risk_level, risk_level,
                              encrypt_text('Case accepted through a client session request.')))
                        accepted_triage_id = cur.lastrowid
                    log_triage_event(cur, client_id, accepted_triage_id, 'Accepted', session.get('user_id'),
                                     notes='Accepted through a session request from the client.')

            cur.execute("UPDATE Appointment SET appoint_status = %s WHERE appoint_id = %s",
                        (new_status, appoint_id))

            cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (client_id,))
            client_user = cur.fetchone()
            if client_user:
                date_str = str(app_row['appoint_date']) if app_row.get('appoint_date') else 'the requested date'
                msg = (f'Your counselor confirmed your consultation on {date_str}.' if new_status == 'Scheduled'
                       else f'Your counselor is unable to take the consultation on {date_str}. Please choose another time or counselor.')
                cur.execute("""
                    INSERT INTO Notification (user_id, appointment_id, notification_title, notification_message, notification_type)
                    VALUES (%s, %s, %s, %s, 'Appointment')
                """, (client_user['user_id'], appoint_id,
                      'Appointment Confirmed' if new_status == 'Scheduled' else 'Appointment Declined', msg))

        conn.commit()
        return jsonify({'status': 'success', 'new_status': new_status})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error in counselor response to appoint_id={appoint_id}: {e}")
        return jsonify({'error': 'Failed to process appointment response.'}), 500
    finally:
        conn.close()


@appointment_bp.route('/api/appointment/<int:appoint_id>/outcome', methods=['POST'])
@roles_required('counselor', 'admin')
def record_session_outcome(appoint_id):
    """Closes a session that has taken place: Completed (rateable by the client) or No-show."""
    data = request.get_json(silent=True) or {}
    outcome = data.get('outcome')
    if outcome not in SESSION_OUTCOMES:
        return jsonify({'error': 'Outcome must be "Completed" or "No-show".'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(f"""
                SELECT a.appoint_id, a.client_id, a.counselor_id, a.appoint_date, a.appoint_status,
                       ({NEEDS_OUTCOME_SQL}) AS needs_outcome
                FROM Appointment a WHERE a.appoint_id = %s FOR UPDATE
            """, (appoint_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({'error': 'Appointment not found.'}), 404
            # Counselors close only their own sessions
            if session.get('role') == 'counselor' and row['counselor_id'] != session.get('counselor_id'):
                return jsonify({'error': 'Unauthorized: You can only close your own sessions.'}), 403
            if not row['needs_outcome']:
                return jsonify({'error': 'Only an agreed session that has already started can be closed.'}), 409

            cur.execute("UPDATE Appointment SET appoint_status = %s WHERE appoint_id = %s", (outcome, appoint_id))

            cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (row['client_id'],))
            client_user = cur.fetchone()
            if client_user:
                date_str = str(row['appoint_date'])
                msg = (f'Your session on {date_str} is marked as completed. You can now rate it.'
                       if outcome == 'Completed' else
                       f'Your session on {date_str} was marked as missed. Please book a new time with your counselor.')
                cur.execute("""
                    INSERT INTO Notification (user_id, appointment_id, notification_title, notification_message, notification_type)
                    VALUES (%s, %s, %s, %s, 'Appointment')
                """, (client_user['user_id'], appoint_id,
                      'Session completed' if outcome == 'Completed' else 'Session missed', msg))
        conn.commit()
        return jsonify({'status': 'success', 'new_status': outcome})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error recording outcome for appoint_id={appoint_id}: {e}")
        return jsonify({'error': 'Failed to record the session outcome.'}), 500
    finally:
        conn.close()


@appointment_bp.route('/api/appointment/<int:appoint_id>/reschedule', methods=['POST'])
@login_required
def reschedule_appointment(appoint_id):
    if not check_appointment_access(appoint_id):
        return jsonify({'error': 'Unauthorized: You do not have permission to reschedule this appointment.'}), 403
        
    data = request.get_json(silent=True) or {}
    new_date = data.get('date')
    new_time = data.get('time')

    valid_dt, dt_err = _validate_date_time(new_date, new_time)
    if not valid_dt:
        return jsonify({'error': dt_err}), 400

    user_role = (session.get('role') or '').lower()
    start_time_fmt = _format_time_str(new_time)
    duration_minutes, dur_err = _parse_duration(data, start_time_fmt)
    if dur_err:
        return jsonify({'error': dur_err}), 400
    end_time_fmt = _calculate_end_time(start_time_fmt, duration_minutes)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # 1. Lock appointment row
            cur.execute("""
                SELECT appoint_status, client_id, counselor_id, appoint_date, appoint_start_time,
                       (appoint_date IS NOT NULL AND
                        TIMESTAMP(appoint_date, COALESCE(appoint_start_time, '00:00:00')) <= NOW()) AS has_started
                FROM Appointment WHERE appoint_id = %s FOR UPDATE
            """, (appoint_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({'error': 'Appointment not found.'}), 404
            if row['appoint_status'] not in RESCHEDULABLE_STATUSES:
                return jsonify({'error': f"Cannot reschedule an appointment that is {row['appoint_status']}."}), 409
            # A session that has started is closed as Completed or No-show instead, like cancelling
            if row['has_started']:
                return jsonify({'error': 'This session has already started and cannot be rescheduled.'}), 409
            if (str(row['appoint_date']) == str(new_date).strip()
                    and time_str(row['appoint_start_time']) == start_time_fmt):
                return jsonify({'error': 'Choose a different date or time from the current one.'}), 400

            counselor_id = row['counselor_id']
            client_id = row['client_id']
            if not _client_account_active(cur, client_id):
                return jsonify({'error': "This client's account is not active, so the session cannot be rescheduled."}), 409
            if not _counselor_account_active(cur, counselor_id):
                return jsonify({'error': 'This counselor is not taking sessions at the moment, so the session cannot be rescheduled.'}), 409

            # 2. Lock Counselor and Client rows to prevent race condition bookings
            cur.execute("SELECT counselor_id FROM Counselor WHERE counselor_id = %s FOR UPDATE", (counselor_id,))
            cur.execute("SELECT client_id FROM Client WHERE client_id = %s FOR UPDATE", (client_id,))
            # A client can only ask for a time the counselor works; the counselor may offer any time
            if user_role == 'client':
                not_working = _outside_working_time(cur, counselor_id, new_date, start_time_fmt, end_time_fmt)
                if not_working:
                    return jsonify({'error': not_working}), 409

            # 3. Check for overlapping active appointments (excluding current appointment)
            available, conflict_err = _check_appointment_conflict(
                cur, counselor_id, client_id, new_date, start_time_fmt, end_time_fmt, exclude_appoint_id=appoint_id
            )
            if not available:
                return jsonify({'error': conflict_err}), 409

            # Determine pending response party
            new_status = 'Pending Client' if user_role == 'counselor' else 'Pending Counselor'

            cur.execute("""
                UPDATE Appointment 
                SET appoint_date = %s, appoint_start_time = %s, appoint_end_time = %s, appoint_status = %s 
                WHERE appoint_id = %s
            """, (new_date, start_time_fmt, end_time_fmt, new_status, appoint_id))

            # Notify the opposite party
            if user_role == 'counselor':
                cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (row['client_id'],))
                u = cur.fetchone()
                if u:
                    cur.execute("""
                        INSERT INTO Notification (user_id, appointment_id, notification_title, notification_message, notification_type)
                        VALUES (%s, %s, 'Appointment Rescheduled', %s, 'Appointment')
                    """, (u['user_id'], appoint_id, f'Your counselor proposed moving your session to {new_date} at {start_time_fmt[:5]}. Accept or decline it from your overview.'))
            else:
                cur.execute("SELECT user_id FROM Counselor WHERE counselor_id = %s", (row['counselor_id'],))
                u = cur.fetchone()
                if u:
                    cur.execute("""
                        INSERT INTO Notification (user_id, appointment_id, notification_title, notification_message, notification_type)
                        VALUES (%s, %s, 'Appointment Reschedule Request', %s, 'Appointment')
                    """, (u['user_id'], appoint_id, f'A client asked to move their session to {new_date} at {start_time_fmt[:5]}. Accept or decline it from your appointments.'))

        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'New time proposed. The session is confirmed again once the other person accepts it.',
            'new_status': new_status,
            'appoint_date': new_date,
            'appoint_start_time': start_time_fmt,
            'appoint_end_time': end_time_fmt
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error rescheduling appointment appoint_id={appoint_id}: {e}")
        return jsonify({'error': 'Failed to reschedule appointment.'}), 500
    finally:
        conn.close()


@appointment_bp.route('/api/appointment/<int:appoint_id>/cancel', methods=['POST', 'DELETE'])
@login_required
def cancel_appointment(appoint_id):
    if not check_appointment_access(appoint_id):
        return jsonify({'error': 'Unauthorized: You do not have permission to cancel this appointment.'}), 403
        
    user_role = (session.get('role') or '').lower()
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT appoint_status, client_id, counselor_id, appoint_date,
                       (appoint_date IS NOT NULL AND
                        TIMESTAMP(appoint_date, COALESCE(appoint_start_time, '00:00:00')) <= NOW()) AS has_started
                FROM Appointment WHERE appoint_id = %s
            """, (appoint_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({'error': 'Appointment not found.'}), 404
            if row['appoint_status'] == 'Cancelled':
                return jsonify({'error': 'Appointment is already cancelled.'}), 409
            # Session history stays accurate: completed or already-started sessions cannot be cancelled
            if row['appoint_status'] == 'Completed' or row['has_started']:
                return jsonify({'error': 'This session has already taken place and cannot be cancelled.'}), 409
            # Only a request, an invitation or an agreed session is still open
            if row['appoint_status'] not in RESCHEDULABLE_STATUSES:
                return jsonify({'error': f"This session is already {str(row['appoint_status']).lower()} and cannot be cancelled."}), 409

            cur.execute("UPDATE Appointment SET appoint_status = 'Cancelled' WHERE appoint_id = %s", (appoint_id,))

            # Notify the other party
            date_str = str(row['appoint_date']) if row.get('appoint_date') else 'scheduled date'
            if user_role == 'counselor':
                cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (row['client_id'],))
                u = cur.fetchone()
                if u:
                    cur.execute("""
                        INSERT INTO Notification (user_id, appointment_id, notification_title, notification_message, notification_type)
                        VALUES (%s, %s, 'Appointment Cancelled', %s, 'Appointment')
                    """, (u['user_id'], appoint_id, f'Your consultation on {date_str} was cancelled by your counselor.'))
            else:
                cur.execute("SELECT user_id FROM Counselor WHERE counselor_id = %s", (row['counselor_id'],))
                u = cur.fetchone()
                if u:
                    cur.execute("""
                        INSERT INTO Notification (user_id, appointment_id, notification_title, notification_message, notification_type)
                        VALUES (%s, %s, 'Appointment Cancelled', %s, 'Appointment')
                    """, (u['user_id'], appoint_id, f'Client consultation on {date_str} has been cancelled.'))

        conn.commit()
        return jsonify({'status': 'success', 'message': 'Appointment cancelled successfully.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error cancelling appointment appoint_id={appoint_id}: {e}")
        return jsonify({'error': 'Failed to cancel appointment.'}), 500
    finally:
        conn.close()
