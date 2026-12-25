import json
import logging
from flask import Blueprint, request, jsonify, session, render_template
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    check_assigned_counselor_access, encrypt_text, decrypt_text, symptom_band, expand_questionnaire,
    log_record_access, log_triage_event, notify, day_text
)

logger = logging.getLogger('MindVision.Progress')
progress_bp = Blueprint('progress_module', __name__)

# ==========================================
# 4. CLIENT PROGRESS MODULE (CRUD & CHARTS)
# ==========================================

@progress_bp.route('/api/progress/<int:client_id>', methods=['GET', 'POST'])
@login_required
def api_progress(client_id):
    if not check_assigned_counselor_access(client_id):
        return jsonify({'error': 'Unauthorized: Caseload access restricted.'}), 403
    if request.method == 'GET':
        log_record_access(client_id)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            if request.method == 'GET':
                cur.execute("SELECT * FROM ClinicalProgress WHERE client_id = %s ORDER BY cp_time DESC", (client_id,))
                progress = []
                for row in cur.fetchall():
                    p_dict = dict(row)
                    p_dict['cp_activity_notes'] = decrypt_text(p_dict.get('cp_activity_notes'))
                    progress.append(p_dict)
                
                # Fetch past assessment history for charting
                cur.execute("""
                    SELECT ca.ca_id, ca.ca_type, ca.ca_total_score, ca.ca_subscale_scores,
                           ap.risk_score, ap.risk_sentiment_result, ca.ca_submitted_at
                    FROM ClinicalAssessment ca
                    LEFT JOIN AIRiskProfile ap ON ca.ca_id = ap.ca_id
                    WHERE ca.client_id = %s AND ca.ca_status = 'Completed'
                    ORDER BY ca.ca_submitted_at ASC, ca.ca_id ASC
                """, (client_id,))
                chart_data = []
                for r in cur.fetchall():
                    row_dict = dict(r)
                    row_dict['ca_submitted_at'] = str(row_dict['ca_submitted_at'])
                    chart_data.append(row_dict)

                if (session.get('role') or '').lower() == 'client':
                    # Clients see their questionnaire scores in plain words; journal AI levels
                    # and scores stay with the counselor, so journals are only counted.
                    journal_count = sum(1 for r in chart_data if r['ca_type'] == 'NLP_Journal')
                    checkins = []
                    for r in chart_data:
                        # PHQ-9 and GAD-7 as they are; a DASS-21 becomes one row per subscale
                        for scale, score in expand_questionnaire(r['ca_type'], r['ca_total_score'], r.get('ca_subscale_scores')):
                            info = symptom_band(scale, score)
                            if info:
                                checkins.append({'ca_id': r['ca_id'], 'ca_type': scale, 'ca_total_score': score,
                                                 'ca_submitted_at': r['ca_submitted_at'], **info})
                    return jsonify({'progress': progress, 'chart_data': checkins,
                                    'journal_count': journal_count})

                return jsonify({'progress': progress, 'chart_data': chart_data})
                
            elif request.method == 'POST':
                if session.get('role') not in ['counselor', 'admin']:
                    return jsonify({'error': 'Access denied: Only counselors and administrators may record clinical progress notes.'}), 403
                    
                data = request.get_json(silent=True) or {}
                goal = (data.get('goal') or '').strip()
                milestone = (data.get('milestone') or '').strip()
                notes = (data.get('notes') or '').strip()
                
                if not goal and not notes:
                    return jsonify({'error': 'Progress goal or observation notes are required.'}), 400
                    
                if len(notes) > 5000:
                    return jsonify({'error': 'Progress notes exceed 5,000 characters.'}), 400
                    
                encrypted_notes = encrypt_text(notes) if notes else ''
                
                if session.get('role') == 'counselor':
                    counselor_id = session.get('counselor_id')
                    if not counselor_id:
                        return jsonify({'error': 'Counselor identity profile not found.'}), 403
                else:
                    # Admin: the note belongs to the client's assigned counselor (same rule as
                    # check_assigned_counselor_access): latest agreed appointment, else the triage case owner
                    cur.execute("""
                        SELECT counselor_id FROM Appointment
                        WHERE client_id = %s AND appoint_status IN ('Scheduled', 'Confirmed', 'Completed')
                        ORDER BY appoint_date DESC LIMIT 1
                    """, (client_id,))
                    app_row = cur.fetchone()
                    counselor_id = app_row['counselor_id'] if app_row else None
                    if not counselor_id:
                        cur.execute("""
                            SELECT counselor_id FROM TriageRecord
                            WHERE client_id = %s AND counselor_id IS NOT NULL
                            ORDER BY triage_id DESC LIMIT 1
                        """, (client_id,))
                        tr_row = cur.fetchone()
                        counselor_id = tr_row['counselor_id'] if tr_row else None
                    if not counselor_id:
                        return jsonify({'error': 'This client has no assigned counselor yet. Assign a counselor before adding progress notes.'}), 400

                cur.execute("""
                    INSERT INTO ClinicalProgress (client_id, counselor_id, cp_goal_parameter, cp_milestone, cp_activity_notes) 
                    VALUES (%s, %s, %s, %s, %s)
                """, (client_id, counselor_id, goal, milestone, encrypted_notes))
            conn.commit()
            return jsonify({'status': 'success', 'message': 'Progress entry recorded successfully.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error handling progress for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to process clinical progress note.'}), 500
    finally:
        conn.close()


@progress_bp.route('/api/progress/edit/<int:cp_id>', methods=['POST'])
@roles_required('admin', 'counselor')
def edit_progress_note(cp_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT client_id, counselor_id FROM ClinicalProgress WHERE cp_id = %s", (cp_id,))
            progress_row = cur.fetchone()
            if not progress_row:
                return jsonify({'error': 'Progress note not found.'}), 404
                
            if session.get('role') == 'counselor':
                counselor_id = session.get('counselor_id')
                if progress_row['counselor_id'] != counselor_id or not check_assigned_counselor_access(progress_row['client_id']):
                    return jsonify({'error': 'Unauthorized: You can only edit progress notes you authored for your assigned caseload.'}), 403

            data = request.get_json(silent=True) or {}
            goal = (data.get('goal') or '').strip()
            milestone = (data.get('milestone') or '').strip()
            notes = (data.get('notes') or '').strip()

            if not goal and not notes:
                return jsonify({'error': 'Progress goal or observation notes are required.'}), 400
            if len(notes) > 5000:
                return jsonify({'error': 'Progress notes exceed 5,000 characters.'}), 400
                
            encrypted_notes = encrypt_text(notes) if notes else ''
            
            cur.execute("""
                UPDATE ClinicalProgress 
                SET cp_goal_parameter = %s, cp_milestone = %s, cp_activity_notes = %s 
                WHERE cp_id = %s
            """, (goal, milestone, encrypted_notes, cp_id))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Progress entry updated successfully.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error editing progress note cp_id={cp_id}: {e}")
        return jsonify({'error': 'Failed to update progress entry.'}), 500
    finally:
        conn.close()


@progress_bp.route('/api/progress/delete/<int:cp_id>', methods=['POST', 'DELETE'])
@roles_required('admin', 'counselor')
def delete_progress_note(cp_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT client_id, counselor_id FROM ClinicalProgress WHERE cp_id = %s", (cp_id,))
            progress_row = cur.fetchone()
            if not progress_row:
                return jsonify({'error': 'Progress entry not found.'}), 404
                
            if session.get('role') == 'counselor':
                counselor_id = session.get('counselor_id')
                if progress_row['counselor_id'] != counselor_id or not check_assigned_counselor_access(progress_row['client_id']):
                    return jsonify({'error': 'Unauthorized: You can only delete progress notes you authored for your assigned caseload.'}), 403
                    
            cur.execute("DELETE FROM ClinicalProgress WHERE cp_id = %s", (cp_id,))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Progress entry deleted.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error deleting progress note cp_id={cp_id}: {e}")
        return jsonify({'error': 'Failed to delete progress entry.'}), 500
    finally:
        conn.close()


@progress_bp.route('/my_progress')
@roles_required('client')
def my_progress():
    client_id = session.get('client_id')
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM ClinicalProgress WHERE client_id = %s ORDER BY cp_time DESC", (client_id,))
            progress = []
            for row in cur.fetchall():
                p_dict = dict(row)
                p_dict['cp_activity_notes'] = decrypt_text(p_dict.get('cp_activity_notes'))
                progress.append(p_dict)
    finally:
        conn.close()
    return render_template('my_progress.html', progress=progress)


# Text decrypt_text returns when a record can no longer be decrypted (e.g. after the key changed)
_UNREADABLE_PREFIX = '[Confidential Encrypted Content'


@progress_bp.route('/my_journal')
@roles_required('client')
def my_journal():
    """The client's own journal entries, read-only (design C, chosen 20 Dec 2026)."""
    return render_template('my_journal.html')


@progress_bp.route('/api/client/journals', methods=['GET'])
@roles_required('client')
def my_journal_entries():
    """
    The signed-in client's own submitted journal entries: date and text only.
    Never the AI profile, type probabilities or triage result (clients do not see AI output),
    never drafts, and never another client's entries (the client id comes from the session).
    """
    client_id = session.get('client_id')
    if not client_id:
        return jsonify({'error': 'Client profile not found.'}), 400
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ca_id, ca_submitted_at, ca_journal
                FROM ClinicalAssessment
                WHERE client_id = %s AND ca_type = 'NLP_Journal' AND ca_status = 'Completed'
                ORDER BY ca_submitted_at DESC, ca_id DESC
            """, (client_id,))
            entries = []
            for row in cur.fetchall():
                text = decrypt_text(row.get('ca_journal')) or ''
                readable = not text.startswith(_UNREADABLE_PREFIX)
                entries.append({
                    'id': row['ca_id'],
                    'submitted_at': row['ca_submitted_at'],
                    'text': text if readable else '',
                    'readable': readable,
                })
        return jsonify({'entries': entries})
    except Exception as e:
        logger.exception(f"Error listing journal entries for client_id={client_id}: {e}")
        return jsonify({'error': 'Your journal entries could not be loaded.'}), 500
    finally:
        conn.close()


# ==========================================
# SAFETY PLAN (since 25 Dec 2026)
# ==========================================

# The parts of a safety plan, in the order a client uses them. They follow the six components described by Stanley and
# Brown (2012); the wording is MindVision's own, because their form may not be changed without permission.
# (key, title, question the counselor can ask the client)
SAFETY_PLAN_PARTS = (
    ('warning_signs', 'Signs that a crisis may be starting', 'What do you notice first when things start to get bad?'),
    ('own_coping', 'Things I can do on my own', 'What has helped you, even a little, without calling anyone?'),
    ('distractions', 'People and places that take my mind off it', 'Where can you go, or who can you be with, to think about something else?'),
    ('support_people', 'People I can ask for help', 'Who could you tell that you are not safe?'),
    ('professionals', 'Professionals and services I can contact', 'Which service would you be willing to call?'),
    ('safer_surroundings', 'Making my surroundings safer', 'What could be put out of reach, and who can help with that?'),
)
SAFETY_PLAN_PART_LENGTH = 2000


def current_safety_plan(cur, client_id):
    """The client's current plan as {'parts': {key: text}, 'saved_at', 'saved_by', 'version', 'readable'}, or None."""
    cur.execute("""
        SELECT p.plan_content, p.plan_created_at, u.user_full_name AS saved_by,
               (SELECT COUNT(*) FROM SafetyPlan v WHERE v.client_id = p.client_id) AS version
        FROM SafetyPlan p
        JOIN Counselor c ON c.counselor_id = p.counselor_id JOIN User u ON u.user_id = c.user_id
        WHERE p.client_id = %s ORDER BY p.plan_id DESC LIMIT 1
    """, (client_id,))
    row = cur.fetchone()
    if not row:
        return None
    try:
        saved = json.loads(decrypt_text(row['plan_content']) or '')
    except ValueError:  # the text can no longer be decrypted, for example after the key changed
        saved = None
    return {'parts': {key: (saved or {}).get(key, '') for key, _, _ in SAFETY_PLAN_PARTS},
            'saved_at': row['plan_created_at'], 'saved_by': row['saved_by'], 'version': row['version'],
            'readable': saved is not None}


def has_safety_plan():
    """
    Whether the signed-in client has a safety plan: their menu shows "My safety plan" only then (base.html). An error
    leaves the menu item out, so it never stops a page from opening.
    """
    try:
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT plan_id FROM SafetyPlan WHERE client_id = %s LIMIT 1", (session.get('client_id'),))
                return cur.fetchone() is not None
        finally:
            conn.close()
    except Exception as e:
        logger.exception(f"Error checking for a safety plan of client_id={session.get('client_id')}: {e}")
        return False


@progress_bp.route('/my_safety_plan')
@roles_required('client')
def my_safety_plan():
    """The client's own current plan, to read or print. Parts that are still empty are left out."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            plan = current_safety_plan(cur, session.get('client_id'))
    finally:
        conn.close()
    parts = [(title, plan['parts'][key]) for key, title, _ in SAFETY_PLAN_PARTS if plan['parts'][key]] if plan else []
    return render_template('my_safety_plan.html', plan=plan, parts=parts,
                           saved_on=day_text(plan['saved_at']) if plan else None)


@progress_bp.route('/api/safety_plan/<int:client_id>', methods=['GET', 'POST'])
@login_required
def safety_plan(client_id):
    """
    The client's safety plan. The assigned counselor writes it together with the client; the client and administrators
    can read it. Every save is a new version and is entered in the triage history.
    """
    if not check_assigned_counselor_access(client_id):
        return jsonify({'error': 'Unauthorized: Caseload access restricted.'}), 403
    role = (session.get('role') or '').lower()
    if request.method == 'POST' and role != 'counselor':
        return jsonify({'error': "Only the client's counselor can write the safety plan."}), 403
    if request.method == 'GET':
        log_record_access(client_id)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            if request.method == 'GET':
                return jsonify({'plan': current_safety_plan(cur, client_id),
                                'parts': [{'key': k, 'title': t, 'question': q} for k, t, q in SAFETY_PLAN_PARTS]})

            data = request.get_json(silent=True) or {}
            parts = {key: (data.get(key) or '').strip() for key, _, _ in SAFETY_PLAN_PARTS}
            if not any(parts.values()):
                return jsonify({'error': 'Fill in at least one part of the plan.'}), 400
            for key, title, _ in SAFETY_PLAN_PARTS:
                if len(parts[key]) > SAFETY_PLAN_PART_LENGTH:
                    return jsonify({'error': f'"{title}" can be at most {SAFETY_PLAN_PART_LENGTH:,} characters long.'}), 400
            cur.execute("SELECT user_id FROM Client WHERE client_id = %s FOR UPDATE", (client_id,))
            client = cur.fetchone()
            if not client:
                return jsonify({'error': 'Client not found.'}), 404
            cur.execute("INSERT INTO SafetyPlan (client_id, counselor_id, plan_content) VALUES (%s, %s, %s)",
                        (client_id, session.get('counselor_id'), encrypt_text(json.dumps(parts))))
            cur.execute("""
                SELECT triage_id FROM TriageRecord WHERE client_id = %s AND counselor_id = %s ORDER BY triage_id DESC LIMIT 1
            """, (client_id, session.get('counselor_id')))
            case = cur.fetchone() or {}
            empty = [title for key, title, _ in SAFETY_PLAN_PARTS if not parts[key]]
            log_triage_event(cur, client_id, case.get('triage_id'), 'Safety plan saved', session.get('user_id'),
                             notes='Still empty: ' + '; '.join(empty) + '.' if empty else 'All six parts are filled in.')
            notify(cur, client['user_id'], 'Your safety plan was saved',
                   'Your counselor saved the safety plan you made together. You can read it at any time under My safety plan.',
                   'System')
            plan = current_safety_plan(cur, client_id)
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Safety plan saved.', 'plan': plan, 'empty_parts': empty})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error handling the safety plan of client_id={client_id}: {e}")
        return jsonify({'error': 'The safety plan could not be opened or saved.'}), 500
    finally:
        conn.close()
