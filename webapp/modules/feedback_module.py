import logging
from flask import Blueprint, request, jsonify, session
from modules.common import (
    get_db, login_required, roles_required, FEEDBACK_ELIGIBLE_SQL
)

logger = logging.getLogger('MindVision.Feedback')
feedback_bp = Blueprint('feedback_module', __name__)

# ==========================================
# 8. FEEDBACK & RATINGS MODULE
# ==========================================

@feedback_bp.route('/api/feedback', methods=['POST'])
@roles_required('client')
def submit_feedback():
    client_id = session.get('client_id')
    if not client_id:
        return jsonify({'error': 'Client profile not found in session.'}), 400

    data = request.get_json(silent=True) or {}
    appoint_id = data.get('appoint_id')
    rating = data.get('rating')
    comment = (data.get('comment') or '').strip()
    
    if not appoint_id:
        return jsonify({'error': 'appoint_id parameter is required.'}), 400
        
    if not isinstance(rating, int) or isinstance(rating, bool) or not (1 <= rating <= 5):
        return jsonify({'error': 'Rating must be an integer between 1 and 5.'}), 400

    if len(comment) > 2000:
        return jsonify({'error': 'Feedback comment exceeds 2,000 characters.'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Verify appointment belongs to this client to prevent IDOR feedback injection
            cur.execute("""
                SELECT appoint_id, appoint_status 
                FROM Appointment 
                WHERE appoint_id = %s AND client_id = %s
            """, (appoint_id, client_id))
            app_row = cur.fetchone()
            if not app_row:
                return jsonify({'error': 'Unauthorized: Appointment not found in your consultation records.'}), 403

            # Only sessions that have actually taken place, and only once per session
            cur.execute("SELECT 1 FROM Feedback WHERE appoint_id = %s LIMIT 1", (appoint_id,))
            if cur.fetchone():
                return jsonify({'error': 'You have already given feedback for this session. You can edit it instead.'}), 409
            cur.execute(f"SELECT 1 FROM Appointment a WHERE a.appoint_id = %s AND {FEEDBACK_ELIGIBLE_SQL}", (appoint_id,))
            if not cur.fetchone():
                return jsonify({'error': 'Feedback opens once the session has taken place.'}), 400

            cur.execute("""
                INSERT INTO Feedback (client_id, appoint_id, feedback_rating, feedback_comment, feedback_status) 
                VALUES (%s, %s, %s, %s, 'Submitted')
            """, (client_id, appoint_id, rating, comment))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Feedback submitted successfully.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error submitting feedback for appoint_id={appoint_id}: {e}")
        return jsonify({'error': 'Failed to record feedback at this time.'}), 500
    finally:
        conn.close()


@feedback_bp.route('/api/reports/feedback', methods=['GET'])
@roles_required('admin', 'counselor')
def get_feedback_reports():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if session.get('role') == 'admin':
                cur.execute("""
                    SELECT f.*, u.user_full_name as client_name, a.appoint_date, couns_u.user_full_name as counselor_name
                    FROM Feedback f
                    JOIN Client c ON f.client_id = c.client_id
                    JOIN User u ON c.user_id = u.user_id
                    JOIN Appointment a ON f.appoint_id = a.appoint_id
                    JOIN Counselor couns ON a.counselor_id = couns.counselor_id
                    JOIN User couns_u ON couns.user_id = couns_u.user_id
                    ORDER BY f.feedback_submitted_at DESC
                """)
            else:
                counselor_id = session.get('counselor_id')
                cur.execute("""
                    SELECT f.*, u.user_full_name as client_name, a.appoint_date
                    FROM Feedback f
                    JOIN Client c ON f.client_id = c.client_id
                    JOIN User u ON c.user_id = u.user_id
                    JOIN Appointment a ON f.appoint_id = a.appoint_id
                    WHERE a.counselor_id = %s
                    ORDER BY f.feedback_submitted_at DESC
                """, (counselor_id,))
            feedbacks = [dict(row) for row in cur.fetchall()]
        return jsonify({'status': 'success', 'feedback_reports': feedbacks, 'reports': feedbacks})
    except Exception as e:
        logger.exception(f"Error retrieving feedback reports: {e}")
        return jsonify({'error': 'Failed to retrieve feedback reports.'}), 500
    finally:
        conn.close()


@feedback_bp.route('/api/feedback/edit/<int:feedback_id>', methods=['POST'])
@roles_required('client')  # only the client who wrote it; admins moderate by deleting
def edit_feedback(feedback_id):
    data = request.get_json(silent=True) or {}
    rating = data.get('rating')
    comment = (data.get('comment') or '').strip()
    if len(comment) > 2000:
        return jsonify({'error': 'Feedback comment exceeds 2,000 characters.'}), 400

    if rating is not None and (not isinstance(rating, int) or isinstance(rating, bool) or not (1 <= rating <= 5)):
        return jsonify({'error': 'Rating must be an integer between 1 and 5.'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT client_id, feedback_rating FROM Feedback WHERE feedback_id = %s", (feedback_id,))
            f_row = cur.fetchone()
            if not f_row:
                return jsonify({'error': 'Feedback record not found.'}), 404
            if f_row['client_id'] != session.get('client_id'):
                return jsonify({'error': 'Unauthorized: You can only edit your own feedback.'}), 403

            # Keep the existing rating when none is sent
            new_rating = rating if rating is not None else f_row['feedback_rating']
            cur.execute(
                "UPDATE Feedback SET feedback_rating = %s, feedback_comment = %s WHERE feedback_id = %s",
                (new_rating, comment, feedback_id)
            )
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Feedback updated.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error editing feedback id={feedback_id}: {e}")
        return jsonify({'error': 'Failed to update feedback.'}), 500
    finally:
        conn.close()


@feedback_bp.route('/api/feedback/delete/<int:feedback_id>', methods=['POST', 'DELETE'])
@roles_required('admin')
def delete_feedback(feedback_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM Feedback WHERE feedback_id = %s", (feedback_id,))
            deleted = cur.rowcount
        conn.commit()
        if not deleted:
            return jsonify({'error': 'Feedback record not found.'}), 404
        return jsonify({'status': 'success', 'message': 'Feedback deleted.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error deleting feedback id={feedback_id}: {e}")
        return jsonify({'error': 'Failed to delete feedback.'}), 500
    finally:
        conn.close()
