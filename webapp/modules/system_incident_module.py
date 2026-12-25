import os
import re
import time
from datetime import datetime, timezone
from flask import Blueprint, request, jsonify, render_template, redirect, url_for, session
from backend.clinical_standards import MODEL_TYPES
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    check_appointment_access, perform_live_system_probe, risk_analyzer_model,
    SERVER_START_TIME, encrypt_text, decrypt_text, is_encrypted, FEEDBACK_ELIGIBLE_SQL,
    UPCOMING_SESSION_SQL, RECORD_VISIT_MINUTES, resolve_assigned_counselor, counselor_leave, latest_checkins,
    session_timing, day_text, time_str
)
from backend.alert_service import outbox_summary

system_incident_bp = Blueprint('system_incident_module', __name__)

# Account-status changes are written to SystemIncident as audit entries (AUDIT-USER-*).
# They are not service incidents, so uptime statistics and incident lists leave them out.
NOT_AUDIT_SQL = "(incident_code IS NULL OR incident_code NOT LIKE 'AUDIT-%%')"


def _mask_email(email):
    """Utility to mask user email to prevent PII leakage in diagnostic logs."""
    if not email or '@' not in email:
        return 'Anonymous'
    user_part, domain_part = email.split('@', 1)
    if len(user_part) <= 2:
        masked_user = user_part[0] + '*'
    else:
        masked_user = user_part[0] + '*' * (len(user_part) - 2) + user_part[-1]
    return f"{masked_user}@{domain_part}"

# ==========================================
# 11. DASHBOARDS & ADMIN LOGS & UPTIME
# ==========================================

def _client_dashboard_data(cur, client_id):
    """Everything the client dashboard cards show. Used by the page and by the live summary endpoint."""
    # "Next session" card: the next agreed session that has not ended yet
    cur.execute(f"""
        SELECT a.appoint_id, a.appoint_date, a.appoint_start_time, a.appoint_end_time, a.appoint_status, a.appoint_type,
               u.user_full_name as counselor_name
        FROM Appointment a
        JOIN Counselor c ON a.counselor_id = c.counselor_id
        JOIN User u ON c.user_id = u.user_id
        WHERE a.client_id = %s AND a.appoint_status IN ('Scheduled', 'Confirmed')
          AND {UPCOMING_SESSION_SQL}
        ORDER BY a.appoint_date ASC, a.appoint_start_time ASC LIMIT 1
    """, (client_id,))
    next_appointment = cur.fetchone()

    # "Your counselor" card: same rule as chat and profile, and until when the counselor is away (never their note)
    counselor_name = counselor_away_until = None
    assigned_id = resolve_assigned_counselor(cur, client_id)
    if assigned_id:
        cur.execute("""
            SELECT u.user_full_name FROM Counselor c JOIN User u ON c.user_id = u.user_id
            WHERE c.counselor_id = %s
        """, (assigned_id,))
        row = cur.fetchone()
        counselor_name = row['user_full_name'] if row else None
        leave = counselor_leave(cur, assigned_id)
        counselor_away_until = day_text(leave['leave_end_date']) if leave else None

    # Feedback card: the latest session that has taken place and has not been rated yet
    cur.execute(f"""
        SELECT a.appoint_id, a.appoint_date, u.user_full_name as counselor_name
        FROM Appointment a
        JOIN Counselor c ON a.counselor_id = c.counselor_id
        JOIN User u ON c.user_id = u.user_id
        WHERE a.client_id = %s AND {FEEDBACK_ELIGIBLE_SQL}
        ORDER BY a.appoint_date DESC, a.appoint_start_time DESC LIMIT 1
    """, (client_id,))
    feedback_appointment = cur.fetchone()

    has_assigned_counselor = bool(assigned_id)

    cur.execute("""
        SELECT client_age_group, client_gender, client_employment_status, client_demographics_completed, client_risk_level
        FROM Client WHERE client_id = %s
    """, (client_id,))
    client_demo = cur.fetchone() or {}
    demographics_completed = bool(client_demo.get('client_demographics_completed'))
    checkins = latest_checkins(cur, client_id)
    return {
        'appointment': next_appointment,
        'counselor_name': counselor_name,
        'counselor_away_until': counselor_away_until,
        'counselor_id': assigned_id,
        'feedback_appointment': feedback_appointment,
        'has_assigned_counselor': has_assigned_counselor,
        'demographics_completed': demographics_completed,
        'client_demographics': client_demo,
        'checkins': checkins,
    }


@system_incident_bp.route('/client_dashboard')
@roles_required('client')
def client_dashboard():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            data = _client_dashboard_data(cur, session.get('client_id'))
        return render_template('client_dashboard.html', **data)
    finally:
        conn.close()


@system_incident_bp.route('/api/client/dashboard_summary', methods=['GET'])
@roles_required('client')
def client_dashboard_summary():
    """Live data for the dashboard cards, so they update after a check-in without reloading the page."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            data = _client_dashboard_data(cur, session.get('client_id'))
        appt = data['appointment']
        fb = data['feedback_appointment']
        return jsonify({
            'status': 'success',
            'checkins': data['checkins'],
            'next_session': ({'date': str(appt['appoint_date']),
                              'start_time': (time_str(appt['appoint_start_time']) or '')[:5] or None,
                              'counselor_name': appt['counselor_name'],
                              'meeting_type': session_timing(dict(appt))['meeting_type']} if appt else None),
            'counselor_name': data['counselor_name'],
            'counselor_away_until': data['counselor_away_until'],
            'has_counselor': data['has_assigned_counselor'],
            'feedback_appointment': ({'appoint_id': fb['appoint_id'], 'date': str(fb['appoint_date']),
                                      'counselor_name': fb['counselor_name']} if fb else None),
            'demographics_completed': data['demographics_completed'],
        })
    finally:
        conn.close()

@system_incident_bp.route('/counselor_dashboard')
@roles_required('counselor')
def counselor_dashboard():
    # The Phase 2 form lists the types a counselor can confirm (Normal + the 8 issues)
    return render_template('counselor_dashboard.html', confirmable_types=MODEL_TYPES)

@system_incident_bp.route('/admin_dashboard')
@roles_required('admin')
def admin_dashboard():
    return render_template('admin_dashboard.html')

@system_incident_bp.route('/admin/uptime')
@roles_required('admin')
def admin_uptime():
    return render_template('admin_uptime.html')

@system_incident_bp.route('/admin/reports')
@roles_required('admin', 'counselor')
def admin_reports():
    return render_template('admin_reports.html')

@system_incident_bp.route('/api/admin/logs', methods=['GET'])
@roles_required('admin')
def admin_system_logs():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id, user_email, user_role, user_created_at FROM User ORDER BY user_id DESC LIMIT 5")
            recent_users = cur.fetchall()
            
            cur.execute("""
                SELECT ca.ca_id, ca.ca_type, ca.ca_submitted_at, ca.client_id, ap.risk_sentiment_result, ap.risk_score
                FROM ClinicalAssessment ca
                JOIN AIRiskProfile ap ON ca.ca_id = ap.ca_id
                ORDER BY ca.ca_submitted_at DESC LIMIT 5
            """)
            recent_assessments = cur.fetchall()
            
            cur.execute("""
                SELECT t.triage_id, t.client_id, t.triage_priority, t.triage_status,
                       COALESCE(t.triage_validated_at, t.triage_reviewed_at) AS triage_time
                FROM TriageRecord t
                ORDER BY t.triage_id DESC LIMIT 5
            """)
            recent_triages = cur.fetchall()
            mail = outbox_summary(cur)

        model_loaded = risk_analyzer_model.model is not None and risk_analyzer_model.tokenizer is not None
        # SERVER_START_TIME is UTC (uptime is measured against utcnow); the other log rows are local time, as the
        # database stores them, so show the start in local time too
        started_local = (SERVER_START_TIME.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
                         .strftime('%Y-%m-%d %H:%M:%S'))
        logs = [
            {"level": "INFO", "timestamp": started_local, "message": "Server process started. Socket.IO chat and WebRTC signalling handlers registered."},
            {"level": "INFO" if model_loaded else "WARN", "timestamp": started_local,
             "message": "AI Profiling Engine: DistilBERT model loaded." if model_loaded
                        else "AI Profiling Engine: model NOT loaded, only crisis and warning wording is checked."},
            {"level": "WARN" if mail['failed'] or not mail['configured'] else "INFO",
             "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
             "message": f"Alert and reminder emails: {mail['sent']} sent, {mail['waiting']} waiting, {mail['failed']} given up."
                        + (f" Last error: {mail['last_error']}" if mail['last_error'] else '')
                        + ('' if mail['configured'] else ' No mail server is set up, so emails are written to dev_mail_outbox.log.')},
        ]

        # Sanitized user logs (mask email to prevent PII leakage)
        for u in recent_users:
            masked = _mask_email(u['user_email'])
            logs.append({
                "level": "INFO",
                "timestamp": str(u['user_created_at'] or 'Recent'),
                "message": f"User account registered: User #{u['user_id']} ({masked}) with role [{u['user_role']}]."
            })

        # Sanitized clinical assessment logs (use ID references instead of patient names)
        for a in recent_assessments:
            sentiment = a.get('risk_sentiment_result')
            lvl = "WARN" if sentiment == 'Moderate' else ("ERROR" if sentiment == 'Severe' else "INFO")
            if a.get('ca_type') == 'NLP_Journal':
                # A journal opened a triage case only at Moderate or Severe; entries saved before 13 Dec 2026
                # can carry another level (Minimal, Low, Medium) without a case
                outcome = f"triage case opened [{sentiment}]" if sentiment in ('Moderate', 'Severe') else "no triage case"
                message = f"AI journal check #{a['ca_id']} for Client #{a['client_id']}: {outcome}."
            else:
                score = round(float(a.get('risk_score') or 0.0), 3)
                message = (f"Assessment #{a['ca_id']} ({a.get('ca_type')}) for Client #{a['client_id']}: "
                           f"Risk Level [{sentiment or 'Minimal'}], Score [{score}].")
            logs.append({
                "level": lvl,
                "timestamp": str(a['ca_submitted_at']),
                "message": message
            })

        # Sanitized triage logs
        for t in recent_triages:
            priority = t.get('triage_priority') or 'Minimal'
            lvl = "ERROR" if priority == 'Severe' else ("WARN" if priority == 'Moderate' else "INFO")
            logs.append({
                "level": lvl,
                "timestamp": str(t['triage_time']) if t.get('triage_time') else "",
                "message": f"Triage Alert #{t['triage_id']} flagged for Client #{t['client_id']} with priority [{priority}] - Status: {t['triage_status']}."
            })

        return jsonify({'status': 'success', 'logs': logs})
    finally:
        conn.close()

ACCESS_LOG_PAGE = 100


@system_incident_bp.route('/admin/record_access')
@roles_required('admin')
def admin_record_access():
    return render_template('admin_access.html', visit_minutes=RECORD_VISIT_MINUTES)


@system_incident_bp.route('/api/admin/access_log', methods=['GET'])
@roles_required('admin')
def record_access_log():
    """
    Who opened which client's record, latest visit first, ACCESS_LOG_PAGE visits at a time: ?client_id= and ?user_id=
    (the person who opened it) narrow the list, ?before= (an access_id) continues it. 'clients' and 'viewers' are the
    people in the whole log, for the filters. Read-only: no route changes the log.
    """
    client_id, user_id, before = (request.args.get(name, type=int) for name in ('client_id', 'user_id', 'before'))
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT l.access_id, l.client_id, cu.user_full_name AS client_name, l.user_id,
                       vu.user_full_name AS viewer_name, vu.user_role AS viewer_role, l.access_basis,
                       l.access_first_at, l.access_last_at
                FROM RecordAccessLog l
                JOIN Client c ON c.client_id = l.client_id JOIN User cu ON cu.user_id = c.user_id
                JOIN User vu ON vu.user_id = l.user_id
                WHERE (%s IS NULL OR l.client_id = %s) AND (%s IS NULL OR l.user_id = %s)
                  AND (%s IS NULL OR l.access_id < %s)
                ORDER BY l.access_id DESC LIMIT %s
            """, (client_id, client_id, user_id, user_id, before, before, ACCESS_LOG_PAGE + 1))
            visits = cur.fetchall()
            cur.execute("""
                SELECT DISTINCT l.client_id AS id, u.user_full_name AS name
                FROM RecordAccessLog l JOIN Client c ON c.client_id = l.client_id JOIN User u ON u.user_id = c.user_id
                ORDER BY name, id
            """)
            clients = cur.fetchall()
            cur.execute("""
                SELECT DISTINCT l.user_id AS id, u.user_full_name AS name
                FROM RecordAccessLog l JOIN User u ON u.user_id = l.user_id ORDER BY name, id
            """)
            return jsonify({'status': 'success', 'visits': visits[:ACCESS_LOG_PAGE], 'more': len(visits) > ACCESS_LOG_PAGE,
                            'clients': clients, 'viewers': cur.fetchall()})
    finally:
        conn.close()


@system_incident_bp.route('/api/admin/purge_logs', methods=['POST'])
@roles_required('admin')
def purge_system_logs():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM SystemHealthLog WHERE log_time < DATE_SUB(NOW(), INTERVAL 7 DAY)")
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Old health logs purged successfully.'})
    except Exception:
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'Failed to purge health logs.'}), 500
    finally:
        conn.close()

_DURATION_RE = re.compile(r'(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)\b', re.IGNORECASE)


def _duration_minutes(text):
    """Parses free-text durations such as '8 minutes' or '1 hour 20 min'. Returns None if unparseable."""
    if not text:
        return None
    total = 0.0
    found = False
    for value, unit in _DURATION_RE.findall(text):
        found = True
        unit = unit.lower()
        if unit.startswith('h'):
            total += float(value) * 60
        elif unit.startswith('s'):
            total += float(value) / 60
        else:
            total += float(value)
    return total if found else None


def _fmt_ms(value):
    return f"{value}ms" if value is not None else "Not measured"


@system_incident_bp.route('/api/admin/uptime_stats', methods=['GET'])
@roles_required('admin')
def admin_uptime_stats():
    """
    System health summary built only from real measurements:
    the live probe run now, the stored SystemHealthLog probes, and recorded incidents.
    Anything the system does not measure is returned as None / 'Not measured'.
    """
    live_probe = perform_live_system_probe()
    uptime_delta = datetime.utcnow() - SERVER_START_TIME
    hours, remainder = divmod(int(uptime_delta.total_seconds()), 3600)
    minutes, seconds = divmod(remainder, 60)
    uptime_str = f"{hours}h {minutes}m {seconds}s"

    db_incidents, hourly_rows, window = [], [], {}
    if live_probe['db_status'] == 'Operational':
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute(f"SELECT * FROM SystemIncident WHERE {NOT_AUDIT_SQL} ORDER BY incident_time DESC")
                db_incidents = cur.fetchall()

                # Average only the latencies that were actually measured
                cur.execute("""
                    SELECT
                        HOUR(log_time) as h,
                        ROUND(AVG(
                            (IFNULL(db_latency_ms, 0) + IFNULL(ai_latency_ms, 0) + IFNULL(api_latency_ms, 0)) /
                            NULLIF((db_latency_ms IS NOT NULL) + (ai_latency_ms IS NOT NULL) + (api_latency_ms IS NOT NULL), 0)
                        ), 1) as avg_latency,
                        SUM(CASE WHEN status_text = 'Operational' THEN 1 ELSE 0 END) as op_count,
                        COUNT(*) as total_count
                    FROM SystemHealthLog
                    WHERE DATE(log_time) = CURDATE()
                    GROUP BY HOUR(log_time)
                """)
                hourly_rows = cur.fetchall()

                cur.execute("""
                    SELECT COUNT(*) AS probes,
                           SUM(CASE WHEN status_text = 'Operational' THEN 1 ELSE 0 END) AS ok_probes,
                           COUNT(DISTINCT DATE(log_time)) AS days_with_data,
                           MIN(log_time) AS first_probe
                    FROM SystemHealthLog
                    WHERE log_time >= NOW() - INTERVAL 30 DAY
                """)
                window = cur.fetchone() or {}
        finally:
            conn.close()

    incidents_list = []
    for inc in db_incidents:
        incidents_list.append({
            "id": inc['incident_code'] or f"INC-{inc['incident_id']}",
            "incident_id": inc['incident_id'],
            "timestamp": str(inc['incident_time']),
            "duration": inc['duration_text'] or 'Not recorded',
            "affected_service": inc['affected_service'],
            "error_title": inc['error_title'],
            "error_details": inc['error_details'],
            "root_cause": inc['root_cause'],
            "resolution": inc['resolution'],
            "severity": inc['severity'] or 'Medium',
            "status": inc['incident_status'] or 'Resolved'
        })

    db_hourly_map = {}
    for row in hourly_rows:
        total = float(row['total_count'] or 0)
        if total <= 0:
            continue
        db_hourly_map[row['h']] = {
            'latency': float(row['avg_latency']) if row['avg_latency'] is not None else None,
            'uptime': round((float(row['op_count'] or 0) / total) * 100.0, 1)
        }

    # Hours with no probe are None (a gap on the chart), not 0% or 100%.
    current_hour = datetime.now().hour
    labels, uptimes, latencies = [], [], []
    for h in range(current_hour + 1):
        labels.append(f"{h:02d}:00")
        point = db_hourly_map.get(h)
        uptimes.append(point['uptime'] if point else None)
        latencies.append(point['latency'] if point else None)

    probes = int(window.get('probes') or 0)
    ok_probes = int(window.get('ok_probes') or 0)
    probe_success_pct = round(ok_probes / probes * 100.0, 1) if probes else None

    active_incidents = [inc for inc in incidents_list if (inc['status'] or '').lower() != 'resolved']
    resolved_incidents = [inc for inc in incidents_list if (inc['status'] or '').lower() == 'resolved']
    resolved_durations = [d for d in (_duration_minutes(i['duration']) for i in resolved_incidents) if d is not None]
    mttr = (f"{round(sum(resolved_durations) / len(resolved_durations), 1)} mins"
            if resolved_durations else "No resolved incidents with a recorded duration")

    turn_configured = bool(os.environ.get('MV_TURN_URL'))
    model_loaded = live_probe.get('ai_model_loaded')

    stats = {
        "is_live": True,
        "live_probe": live_probe,
        "summary": {
            "current_status": f"{live_probe['overall_status']} (Live)",
            # Share of stored health probes in the last 30 days that found every component operational.
            # Probes only run when an admin opens this page or triggers one, so this is not continuous uptime.
            "overall_uptime": f"{probe_success_pct}%" if probe_success_pct is not None else "Not measured",
            "uptime_basis": (f"{ok_probes} of {probes} health probes operational (last 30 days)"
                             if probes else "No health probes recorded in the last 30 days"),
            "process_uptime": uptime_str,
            "monitored_days": int(window.get('days_with_data') or 0),
            "first_probe": str(window['first_probe']) if window.get('first_probe') else None,
            "total_incidents": len(incidents_list),
            "active_incidents": len(active_incidents),
            "resolved_incidents": len(resolved_incidents),
            "mttr": mttr,
            "last_probe_time": live_probe['timestamp']
        },
        "timeline": {
            "labels": labels,
            "uptime_percentages": uptimes,
            "response_times_ms": latencies
        },
        # Per-service uptime is not tracked separately, so it is reported as 'Not measured'.
        "services": [
            {"name": "Web & REST API Server", "status": "Operational",
             "uptime": "Not measured", "latency": _fmt_ms(live_probe['api_latency_ms'])},
            {"name": "AI Profiling Engine (DistilBERT)",
             "status": live_probe['ai_status'] if model_loaded else "Degraded (model not loaded)",
             "uptime": "Not measured", "latency": _fmt_ms(live_probe['ai_latency_ms'])},
            {"name": "MySQL Relational Database", "status": live_probe['db_status'],
             "uptime": "Not measured", "latency": _fmt_ms(live_probe['db_latency_ms'])},
            {"name": "Socket.IO Real-time Gateway", "status": "Running in web process",
             "uptime": "Not measured", "latency": "Not measured"},
            {"name": "WebRTC Media Relay",
             "status": "TURN relay configured" if turn_configured else "STUN only (no TURN relay configured)",
             "uptime": "Not measured", "latency": "Not measured"},
        ],
        "downtimes": incidents_list,
        "active_downtimes": active_incidents,
        "resolved_downtimes": resolved_incidents
    }
    return jsonify(stats)


@system_incident_bp.route('/api/admin/probe_live', methods=['POST'])
@roles_required('admin')
def admin_probe_live():
    probe_result = perform_live_system_probe()
    return jsonify({'status': 'success', 'probe': probe_result})

# ==========================================
# 12. SYSTEM INCIDENT MODULE (ADMIN CRUD)
# ==========================================

VALID_SEVERITIES = {'Low', 'Medium', 'High', 'Critical'}
VALID_STATUSES = {'Investigating', 'Mitigated', 'Resolved', 'Monitoring'}

@system_incident_bp.route('/api/admin/incidents', methods=['GET'])
@roles_required('admin')
def get_system_incidents():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT * FROM SystemIncident WHERE {NOT_AUDIT_SQL} ORDER BY incident_time DESC")
            incidents = [dict(row) for row in cur.fetchall()]
            for inc in incidents:
                inc['incident_time'] = str(inc['incident_time'])
        return jsonify({'status': 'success', 'incidents': incidents})
    finally:
        conn.close()

@system_incident_bp.route('/api/admin/incidents/add', methods=['POST'])
@roles_required('admin')
def add_system_incident():
    data = request.json or {}
    code = (data.get('incident_code') or f"INC-{int(time.time()) % 10000}").strip()
    service = (data.get('affected_service') or 'Web & REST API Server').strip()
    title = (data.get('error_title') or 'System Telemetry Warning').strip()
    details = (data.get('error_details') or '').strip()
    cause = (data.get('root_cause') or 'Under investigation').strip()
    resolution = (data.get('resolution') or 'Not recorded yet').strip()
    severity = (data.get('severity') or 'Medium').strip()
    status = (data.get('incident_status') or 'Investigating').strip()
    duration = (data.get('duration_text') or 'Not recorded').strip()
    
    if len(code) > 50:
        return jsonify({'status': 'error', 'message': 'Incident code cannot exceed 50 characters.'}), 400
    if len(service) > 100:
        return jsonify({'status': 'error', 'message': 'Affected service cannot exceed 100 characters.'}), 400
    if len(title) > 255:
        return jsonify({'status': 'error', 'message': 'Error title cannot exceed 255 characters.'}), 400
    if len(details) > 5000:
        return jsonify({'status': 'error', 'message': 'Error details cannot exceed 5,000 characters.'}), 400
    if len(cause) > 2000:
        return jsonify({'status': 'error', 'message': 'Root cause cannot exceed 2,000 characters.'}), 400
    if len(resolution) > 2000:
        return jsonify({'status': 'error', 'message': 'Resolution cannot exceed 2,000 characters.'}), 400
    if severity not in VALID_SEVERITIES:
        severity = 'Medium'
    if status not in VALID_STATUSES:
        status = 'Investigating'
    if len(duration) > 50:
        duration = 'Not recorded'

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO SystemIncident (incident_code, duration_text, affected_service, error_title, error_details, root_cause, resolution, severity, incident_status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (code, duration, service, title, details, cause, resolution, severity, status))
            incident_id = cur.lastrowid
        conn.commit()
        return jsonify({'status': 'success', 'incident_id': incident_id, 'message': 'System incident logged.'}), 201
    except Exception:
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'Failed to record system incident.'}), 500
    finally:
        conn.close()

@system_incident_bp.route('/api/admin/incidents/edit/<int:incident_id>', methods=['POST'])
@roles_required('admin')
def edit_system_incident(incident_id):
    data = request.json or {}
    service = data.get('affected_service')
    title = data.get('error_title')
    details = data.get('error_details')
    cause = data.get('root_cause')
    resolution = data.get('resolution')
    severity = data.get('severity')
    status = data.get('incident_status')
    duration = data.get('duration_text')
    
    if service is not None and len(service) > 100:
        return jsonify({'status': 'error', 'message': 'Service cannot exceed 100 characters.'}), 400
    if title is not None and len(title) > 255:
        return jsonify({'status': 'error', 'message': 'Title cannot exceed 255 characters.'}), 400
    if details is not None and len(details) > 5000:
        return jsonify({'status': 'error', 'message': 'Details cannot exceed 5,000 characters.'}), 400
    if severity is not None and severity not in VALID_SEVERITIES:
        return jsonify({'status': 'error', 'message': f'Invalid severity. Allowed: {", ".join(VALID_SEVERITIES)}'}), 400
    if status is not None and status not in VALID_STATUSES:
        return jsonify({'status': 'error', 'message': f'Invalid status. Allowed: {", ".join(VALID_STATUSES)}'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Audit entries (AUDIT-...) are not incidents: they cannot be changed or removed here
            cur.execute(f"SELECT incident_id FROM SystemIncident WHERE incident_id = %s AND {NOT_AUDIT_SQL}", (incident_id,))
            if not cur.fetchone():
                return jsonify({'status': 'error', 'message': 'Incident not found.'}), 404
                
            cur.execute("""
                UPDATE SystemIncident 
                SET affected_service = IFNULL(%s, affected_service),
                    error_title = IFNULL(%s, error_title),
                    error_details = IFNULL(%s, error_details),
                    root_cause = IFNULL(%s, root_cause),
                    resolution = IFNULL(%s, resolution),
                    severity = IFNULL(%s, severity),
                    incident_status = IFNULL(%s, incident_status),
                    duration_text = IFNULL(%s, duration_text)
                WHERE incident_id = %s
            """, (service, title, details, cause, resolution, severity, status, duration, incident_id))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'System incident updated successfully.'})
    except Exception:
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'Failed to update system incident.'}), 500
    finally:
        conn.close()

@system_incident_bp.route('/api/admin/incidents/delete/<int:incident_id>', methods=['POST', 'DELETE'])
@roles_required('admin')
def delete_system_incident(incident_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Audit entries (AUDIT-...) are not incidents: they cannot be changed or removed here
            cur.execute(f"SELECT incident_id FROM SystemIncident WHERE incident_id = %s AND {NOT_AUDIT_SQL}", (incident_id,))
            if not cur.fetchone():
                return jsonify({'status': 'error', 'message': 'Incident record not found.'}), 404
            cur.execute("DELETE FROM SystemIncident WHERE incident_id = %s", (incident_id,))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'System incident record deleted.'})
    except Exception:
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'Failed to delete incident record.'}), 500
    finally:
        conn.close()
