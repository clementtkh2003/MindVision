import logging
from flask import Blueprint, request, jsonify, session, render_template
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    check_assigned_counselor_access, encrypt_text, decrypt_text, symptom_band, expand_questionnaire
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
                    ORDER BY ca.ca_submitted_at ASC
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
