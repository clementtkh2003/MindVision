import logging
from flask import Blueprint, request, jsonify, session
from modules.common import (
    get_db, login_required, roles_required, check_client_access, check_assigned_counselor_access
)

VALID_NOTIFICATION_TYPES = {'Alert', 'Reminder', 'Appointment', 'Triage', 'System', 'Consultation', 'Chat'}

logger = logging.getLogger('MindVision.Notification')
notification_bp = Blueprint('notification_module', __name__)

# ==========================================
# 9. NOTIFICATION MODULE (CRUD & ALERTS)
# ==========================================

@notification_bp.route('/api/notifications', methods=['GET'])
@login_required
def get_user_notifications():
    user_id = session.get('user_id')
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT notification_id, notification_title, notification_message, notification_type, 
                       notification_read_status, notification_sent_at
                FROM Notification 
                WHERE user_id = %s 
                ORDER BY notification_sent_at DESC, notification_id DESC LIMIT 30
            """, (user_id,))
            notifications = []
            for r in cur.fetchall():
                d = dict(r)
                d['notification_sent_at'] = str(d['notification_sent_at'])
                notifications.append(d)
        return jsonify({'status': 'success', 'notifications': notifications})
    except Exception as e:
        logger.exception(f"Error fetching notifications for user_id={user_id}: {e}")
        return jsonify({'error': 'Failed to retrieve notifications.'}), 500
    finally:
        conn.close()


@notification_bp.route('/api/notifications/send', methods=['POST'])
@roles_required('admin', 'counselor')
def send_notification():
    data = request.get_json(silent=True) or {}
    target_user_id = data.get('user_id')
    title = (data.get('title') or 'Clinical Notification').strip()
    message = (data.get('message') or '').strip()
    notif_type = data.get('type') or 'Alert'
    
    if not target_user_id or not message:
        return jsonify({'error': 'user_id and message are required parameters.'}), 400
    if notif_type not in VALID_NOTIFICATION_TYPES:
        return jsonify({'error': f"Invalid notification type. Allowed: {', '.join(sorted(VALID_NOTIFICATION_TYPES))}."}), 400
    if len(title) > 255:
        return jsonify({'error': 'Notification title exceeds 255 characters.'}), 400
        
    if len(message) > 2000:
        return jsonify({'error': 'Notification message exceeds 2,000 characters.'}), 400
        
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Verify recipient user exists
            cur.execute("SELECT user_id, user_role FROM User WHERE user_id = %s", (target_user_id,))
            target_user = cur.fetchone()
            if not target_user:
                return jsonify({'error': 'Target user not found.'}), 404

            # Counselors may only notify clients they are currently assigned to
            if session.get('role') == 'counselor':
                cur.execute("SELECT client_id FROM Client WHERE user_id = %s", (target_user_id,))
                target_client = cur.fetchone()
                if not target_client or not check_assigned_counselor_access(target_client['client_id']):
                    return jsonify({'error': 'Unauthorized: You can only dispatch notifications to clients in your caseload.'}), 403
                    
            cur.execute("""
                INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                VALUES (%s, %s, %s, %s)
            """, (target_user_id, title, message, notif_type))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Notification dispatched successfully.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error sending notification to user_id={target_user_id}: {e}")
        return jsonify({'error': 'Failed to send notification.'}), 500
    finally:
        conn.close()


@notification_bp.route('/api/notifications/mark_read/<int:notification_id>', methods=['POST'])
@login_required
def mark_notification_read(notification_id):
    user_id = session.get('user_id')
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE Notification 
                SET notification_read_status = 'Read' 
                WHERE notification_id = %s AND user_id = %s
            """, (notification_id, user_id))
            if cur.rowcount == 0:
                return jsonify({'error': 'Notification not found or unauthorized.'}), 404
        conn.commit()
        return jsonify({'status': 'success'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error marking notification read for id={notification_id}: {e}")
        return jsonify({'error': 'Failed to update notification.'}), 500
    finally:
        conn.close()


@notification_bp.route('/api/notifications/mark_all_read', methods=['POST'])
@login_required
def mark_all_notifications_read():
    user_id = session.get('user_id')
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE Notification SET notification_read_status = 'Read' WHERE user_id = %s", (user_id,))
        conn.commit()
        return jsonify({'status': 'success'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error marking all notifications read for user_id={user_id}: {e}")
        return jsonify({'error': 'Failed to mark notifications read.'}), 500
    finally:
        conn.close()


@notification_bp.route('/api/notifications/delete/<int:notification_id>', methods=['POST', 'DELETE'])
@login_required
def delete_notification(notification_id):
    user_id = session.get('user_id')
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM Notification WHERE notification_id = %s AND user_id = %s", (notification_id, user_id))
            if cur.rowcount == 0:
                return jsonify({'error': 'Notification not found or unauthorized.'}), 404
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Notification deleted.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error deleting notification id={notification_id}: {e}")
        return jsonify({'error': 'Failed to delete notification.'}), 500
    finally:
        conn.close()
