import logging
import os
from flask import Blueprint, request, jsonify, render_template, redirect, url_for, session
from datetime import datetime
from flask_socketio import emit, join_room, leave_room, disconnect
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    check_consultation_access, encrypt_text, decrypt_text,
    _validate_current_user_account, resolve_assigned_counselor, log_record_access
)

logger = logging.getLogger('MindVision.Chat')
chat_bp = Blueprint('chat_module', __name__)


def _resolve_assigned_counselor(cur, client_id):
    """Resolves the verified assigned counselor for this client (shared rule in common.py)."""
    return resolve_assigned_counselor(cur, client_id)


def _thread_counselor(cur, client_id):
    """Which counselor's conversation with this client the current user may see.
    Returns (counselor_id, see_all). A chat thread is the pair (client, counselor):
    counselors see only their own thread, clients see the thread with their current
    counselor, and admins see every thread for oversight."""
    role = (session.get('role') or '').lower()
    if role == 'admin':
        return None, True
    if role == 'counselor':
        return session.get('counselor_id'), False
    return _resolve_assigned_counselor(cur, client_id), False


def _fetch_thread(cur, client_id, client_user_id):
    counselor_id, see_all = _thread_counselor(cur, client_id)
    if not see_all and not counselor_id:
        return [], None, see_all
    sql = "SELECT * FROM Chat WHERE user_id = %s AND (is_deleted IS NULL OR is_deleted = 0)"
    params = [client_user_id]
    if not see_all:
        sql += " AND counselor_id = %s"
        params.append(counselor_id)
    cur.execute(sql + " ORDER BY chat_sent_at ASC, chat_id ASC", params)
    messages = []
    for row in cur.fetchall():
        m_dict = dict(row)
        m_dict['chat_content'] = decrypt_text(m_dict.get('chat_content'))
        messages.append(m_dict)
    return messages, counselor_id, see_all


def _mark_thread_read(cur, client_id, client_user_id):
    counselor_id, see_all = _thread_counselor(cur, client_id)
    if not see_all and not counselor_id:
        return
    other_role = 'Counselor' if session.get('role') == 'client' else 'Client'
    sql = "UPDATE Chat SET chat_status = 'Read' WHERE user_id = %s AND chat_role = %s"
    params = [client_user_id, other_role]
    if not see_all:
        sql += " AND counselor_id = %s"
        params.append(counselor_id)
    cur.execute(sql, params)


def _chat_room(client_id, counselor_id):
    return f"room_{client_id}_{counselor_id}"


# Set by register_socketio_events so HTTP routes can push live updates too.
_socketio = None


def _broadcast_new_message(client_id, counselor_id, sender_role, message):
    """Messages saved through the REST API reach open chat pages straight away."""
    if _socketio is None or not counselor_id:
        return
    try:
        _socketio.emit('new_message', {
            'role': sender_role,
            'message': message,
            'timestamp': datetime.now().strftime('%H:%M')
        }, to=_chat_room(client_id, counselor_id))
    except Exception as e:
        logger.warning(f"Live chat broadcast failed for client_id={client_id}: {e}")


# ==========================================
# 6. SECURE CONSULTATION CHAT & WEBRTC
# ==========================================

@chat_bp.route('/my_chat')
@roles_required('client')
def my_chat():
    client_id = session.get('client_id')
    conn = get_db()
    try:
        with conn.cursor() as cur:
            counselor_id = _resolve_assigned_counselor(cur, client_id)
    finally:
        conn.close()
    return render_template('client_chat.html', client_id=client_id, counselor_id=counselor_id)


@chat_bp.route('/chat/<int:client_id>')
@login_required
def chat_view(client_id):
    if not check_consultation_access(client_id):
        return redirect(url_for('auth_module.index'))
    # Clients use their own chat page; counselors/admins chat from the client detail page.
    if (session.get('role') or '').lower() == 'client':
        return redirect(url_for('chat_module.my_chat'))
    return redirect(url_for('triage_module.client_detail', client_id=client_id))


@chat_bp.route('/api/chat/delete/<int:chat_id>', methods=['POST', 'DELETE'])
@login_required
def delete_chat_message(chat_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM Chat WHERE chat_id = %s", (chat_id,))
            msg = cur.fetchone()
            if not msg:
                return jsonify({'error': 'Message not found.'}), 404

            # Only the sender (or an admin) may retract a message
            user_role = (session.get('role') or '').lower()
            is_owner = (
                user_role == 'admin'
                or (user_role == 'client' and msg['user_id'] == session.get('user_id') and msg['chat_role'] == 'Client')
                or (user_role == 'counselor' and msg['counselor_id'] == session.get('counselor_id') and msg['chat_role'] == 'Counselor')
            )
            if not is_owner:
                return jsonify({'error': 'Unauthorized: You can only delete your own messages.'}), 403

            cur.execute(
                "UPDATE Chat SET is_deleted = 1, chat_content = %s WHERE chat_id = %s",
                (encrypt_text('[Message retracted by user]'), chat_id)
            )
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Message retracted.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error retracting chat message chat_id={chat_id}: {e}")
        return jsonify({'error': 'Failed to retract message.'}), 500
    finally:
        conn.close()


@chat_bp.route('/api/chat/<int:client_id>', methods=['GET', 'POST'])
@login_required
def chat_endpoint(client_id):
    if not check_consultation_access(client_id):
        return jsonify({'error': 'Unauthorized: Consultation chat is strictly restricted to assigned counselors. You must accept this client case before accessing consultation chat.'}), 403
    if request.method == 'GET':
        log_record_access(client_id)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (client_id,))
            client_user_row = cur.fetchone()
            if not client_user_row:
                return jsonify({'error': 'Client not found.'}), 404
            client_user_id = client_user_row['user_id']
            
            if request.method == 'GET':
                messages, _, _ = _fetch_thread(cur, client_id, client_user_id)
                # Auto mark incoming messages in this thread as read
                _mark_thread_read(cur, client_id, client_user_id)
                conn.commit()
                return jsonify({'messages': messages})
                
            elif request.method == 'POST':
                data = request.get_json(silent=True) or {}
                message = (data.get('message') or '').strip()
                if not message:
                    return jsonify({'error': 'Message content cannot be empty.'}), 400
                    
                if len(message) > 3000:
                    return jsonify({'error': 'Message exceeds maximum length of 3,000 characters.'}), 400
                    
                sender_role = 'Client' if session.get('role') == 'client' else 'Counselor'
                if sender_role == 'Client':
                    counselor_id = _resolve_assigned_counselor(cur, client_id)
                    if not counselor_id:
                        return jsonify({'error': 'No assigned counselor found for your consultation caseload.'}), 400
                else:
                    counselor_id = session.get('counselor_id')
                    if not counselor_id:
                        return jsonify({'error': 'Counselor identity profile not found.'}), 403
                
                encrypted_message = encrypt_text(message)
                cur.execute("""
                    INSERT INTO Chat (user_id, counselor_id, chat_status, chat_content, chat_role) 
                    VALUES (%s, %s, %s, %s, %s)
                """, (client_user_id, counselor_id, 'Delivered', encrypted_message, sender_role))
                conn.commit()
                _broadcast_new_message(client_id, counselor_id, sender_role, message)
                return jsonify({'status': 'success'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error handling chat for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to process chat consultation.'}), 500
    finally:
        conn.close()


@chat_bp.route('/api/chat/mark_read/<int:client_id>', methods=['POST'])
@login_required
def mark_chat_read(client_id):
    if not check_consultation_access(client_id):
        return jsonify({'error': 'Unauthorized: Caseload access restricted.'}), 403
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (client_id,))
            urow = cur.fetchone()
            if urow:
                _mark_thread_read(cur, client_id, urow['user_id'])
                conn.commit()
        return jsonify({'status': 'success'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error marking chat read for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to update message status.'}), 500
    finally:
        conn.close()


@chat_bp.route('/video_consult/<int:client_id>')
@login_required
def video_consult(client_id):
    if not check_consultation_access(client_id):
        return redirect(url_for('auth_module.index'))
    role = 'Client' if session.get('role') == 'client' else 'Counselor'
    back_url = url_for('chat_module.my_chat') if role == 'Client' else url_for('triage_module.client_detail', client_id=client_id)
    return render_template('video_consult.html', client_id=client_id, rtc_role=role,
                           ice_servers=get_ice_servers(), back_url=back_url)


def get_ice_servers():
    """Google public STUN by default; a TURN relay is added when MV_TURN_URL is configured."""
    servers = [{'urls': ['stun:stun.l.google.com:19302', 'stun:stun1.l.google.com:19302']}]
    turn_url = os.environ.get('MV_TURN_URL')
    if turn_url:
        servers.append({
            'urls': [u.strip() for u in turn_url.split(',') if u.strip()],
            'username': os.environ.get('MV_TURN_USERNAME', ''),
            'credential': os.environ.get('MV_TURN_CREDENTIAL', ''),
        })
    return servers


def register_socketio_events(socketio):
    global _socketio
    _socketio = socketio

    def _socket_account_ok():
        """Socket events skip the route decorators, so re-check the account on every event."""
        if _validate_current_user_account():
            return True
        emit('error', {'msg': 'Session expired, revoked, or account is inactive. Please log in again.'})
        disconnect()
        return False

    @socketio.on('join_chat')
    def handle_join_chat(data):
        if not _socket_account_ok():
            return
        client_id = data.get('client_id') if isinstance(data, dict) else None
        if client_id and check_consultation_access(client_id):
            # One room per (client, counselor) thread, so a former counselor gets no live messages
            conn = get_db()
            try:
                with conn.cursor() as cur:
                    counselor_id, see_all = _thread_counselor(cur, client_id)
            finally:
                conn.close()
            if see_all:
                emit('status_response', {'msg': 'Administrators view consultation history through the REST API.'})
                return
            if not counselor_id:
                emit('error', {'msg': 'No assigned counselor found for consultation.'})
                return
            join_room(_chat_room(client_id, counselor_id))
            emit('status_response', {'msg': f"Joined consultation room {client_id}"})
        else:
            emit('error', {'msg': 'Unauthorized: Consultation chat is strictly restricted to assigned counselors. Case must be accepted first.'})

    @socketio.on('send_chat_message')
    def handle_chat_message(data):
        if not _socket_account_ok():
            return
        if not isinstance(data, dict):
            emit('error', {'msg': 'Invalid message payload.'})
            return

        client_id = data.get('client_id')
        # Socket events skip the HTTP request hooks, so check the message type here
        if data.get('message') is not None and not isinstance(data.get('message'), str):
            emit('error', {'msg': 'Message must be text.'})
            return
        msg = (data.get('message') or '').strip()
        if not client_id or not check_consultation_access(client_id):
            emit('error', {'msg': 'Unauthorized: You must be the assigned counselor to send consultation messages.'})
            return

        if not msg:
            emit('error', {'msg': 'Message cannot be empty.'})
            return
            
        if len(msg) > 3000:
            emit('error', {'msg': 'Message exceeds length limit.'})
            return

        sender_role = 'Client' if session.get('role') == 'client' else 'Counselor'
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (client_id,))
                client_user = cur.fetchone()
                if not client_user:
                    emit('error', {'msg': 'Client record not found.'})
                    return
                client_user_id = client_user['user_id']

                if sender_role == 'Client':
                    counselor_id = _resolve_assigned_counselor(cur, client_id)
                    if not counselor_id:
                        emit('error', {'msg': 'No assigned counselor found for consultation.'})
                        return
                else:
                    counselor_id = session.get('counselor_id')
                    if not counselor_id:
                        emit('error', {'msg': 'Counselor profile not initialized.'})
                        return

                encrypted_msg = encrypt_text(msg)
                cur.execute("""
                    INSERT INTO Chat (user_id, counselor_id, chat_status, chat_content, chat_role) 
                    VALUES (%s, %s, %s, %s, %s)
                """, (client_user_id, counselor_id, 'Delivered', encrypted_msg, sender_role))
            conn.commit()

            emit('new_message', {
                'role': sender_role,
                'message': msg,
                'timestamp': datetime.now().strftime('%H:%M')
            }, to=_chat_room(client_id, counselor_id))
        except Exception as e:
            conn.rollback()
            logger.exception(f"Socket.IO chat error for client_id={client_id}: {e}")
            emit('error', {'msg': 'Message transmission failed.'})
        finally:
            conn.close()

    # ------------------------------------------
    # WebRTC signaling for the video consultation room.
    # The server only relays SDP offers/answers and ICE candidates between the
    # two peers; the audio/video media itself flows peer-to-peer, encrypted by
    # DTLS-SRTP inside the browser.
    # ------------------------------------------
    rtc_rooms = {}      # client_id -> {sid: role}
    rtc_sid_room = {}   # sid -> client_id
    rtc_sid_counselor = {}  # sid -> counselor_id, for counselors in a room

    def _rtc_room(client_id):
        return f"video_{client_id}"

    def _rtc_client_id(data):
        try:
            return int(data.get('client_id')) if isinstance(data, dict) else None
        except (TypeError, ValueError):
            return None

    def _rtc_authorized(client_id):
        return bool(client_id) and _validate_current_user_account() and check_consultation_access(client_id)

    def _notify_incoming_call(client_id, caller_role):
        """Tells the other party a call is waiting: live banner in the chat room and an in-app notification."""
        conn = get_db()
        try:
            with conn.cursor() as cur:
                # The live banner goes to the same (client, counselor) chat room the chat pages join.
                counselor_id = (session.get('counselor_id') if caller_role == 'Counselor'
                                else _resolve_assigned_counselor(cur, client_id))
                if counselor_id:
                    emit('incoming_call', {'client_id': client_id, 'from_role': caller_role},
                         to=_chat_room(client_id, counselor_id), include_self=False)
                if caller_role == 'Counselor':
                    cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (client_id,))
                    row = cur.fetchone()
                    target_user_id = row['user_id'] if row else None
                else:
                    target_user_id = None
                    if counselor_id:
                        cur.execute("SELECT user_id FROM Counselor WHERE counselor_id = %s", (counselor_id,))
                        row = cur.fetchone()
                        target_user_id = row['user_id'] if row else None
                if target_user_id:
                    cur.execute("""
                        SELECT 1 FROM Notification
                        WHERE user_id = %s AND notification_title = 'Video consultation waiting'
                          AND notification_read_status = 'Unread'
                          AND notification_sent_at > NOW() - INTERVAL 10 MINUTE
                    """, (target_user_id,))
                    if cur.fetchone():
                        target_user_id = None
                if target_user_id:
                    cur.execute("""
                        INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                        VALUES (%s, %s, %s, %s)
                    """, (target_user_id, 'Video consultation waiting',
                          f"Your {'counselor' if caller_role == 'Counselor' else 'client'} has started a secure video call. "
                          f"{'Open Messages' if caller_role == 'Counselor' else 'Open the client record'} and choose Video call to join.",
                          'Consultation'))
            conn.commit()
        except Exception as e:
            conn.rollback()
            logger.warning(f"Could not record incoming-call notification for client_id={client_id}: {e}")
        finally:
            conn.close()

    def _log_video_call(client_id, counselor_id, joined_role):
        """Both people are in the room: record the call in their chat thread ('Video call' row), so it counts
        as a consultation for Phase 2 validation (common.case_consultation). One row per call; a reconnect
        within 10 minutes is the same call."""
        if not counselor_id:
            return
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (client_id,))
                row = cur.fetchone()
                if not row:
                    return
                cur.execute("""
                    SELECT 1 FROM Chat
                    WHERE user_id = %s AND counselor_id = %s AND chat_type = 'Video call'
                      AND chat_sent_at > NOW() - INTERVAL 10 MINUTE
                    LIMIT 1
                """, (row['user_id'], counselor_id))
                if cur.fetchone():
                    return
                cur.execute("""
                    INSERT INTO Chat (user_id, counselor_id, chat_status, chat_content, chat_role, chat_type)
                    VALUES (%s, %s, 'Read', %s, %s, 'Video call')
                """, (row['user_id'], counselor_id,
                      encrypt_text('Video call: client and counselor both joined.'), joined_role))
            conn.commit()
        except Exception as e:
            conn.rollback()
            logger.warning(f"Could not record the video call for client_id={client_id}: {e}")
        finally:
            conn.close()

    def _rtc_leave(sid, notify=True):
        client_id = rtc_sid_room.pop(sid, None)
        rtc_sid_counselor.pop(sid, None)
        if client_id is None:
            return
        members = rtc_rooms.get(client_id, {})
        members.pop(sid, None)
        if not members:
            rtc_rooms.pop(client_id, None)
        leave_room(_rtc_room(client_id), sid=sid)
        if notify:
            emit('rtc_peer_left', {'client_id': client_id}, to=_rtc_room(client_id))

    @socketio.on('rtc_join')
    def handle_rtc_join(data):
        client_id = _rtc_client_id(data)
        if not _rtc_authorized(client_id):
            emit('rtc_error', {'msg': 'Unauthorized: video consultations are limited to the client and their assigned counselor.'})
            return
        members = rtc_rooms.setdefault(client_id, {})
        if request.sid not in members and len(members) >= 2:
            emit('rtc_error', {'msg': 'This consultation room already has two participants.'})
            return

        role = 'Client' if session.get('role') == 'client' else 'Counselor'
        members[request.sid] = role
        rtc_sid_room[request.sid] = client_id
        if role == 'Counselor':
            rtc_sid_counselor[request.sid] = session.get('counselor_id')
        join_room(_rtc_room(client_id))

        peer_present = len(members) == 2
        emit('rtc_joined', {'client_id': client_id, 'role': role, 'peer_present': peer_present})
        if peer_present:
            # The participant who was already waiting creates the SDP offer.
            emit('rtc_peer_joined', {'role': role}, to=_rtc_room(client_id), include_self=False)
            if set(members.values()) == {'Client', 'Counselor'}:
                # Both are in the room: record the call in their chat thread (a consultation for Phase 2)
                counselor_id = next((rtc_sid_counselor.get(sid) for sid in members if sid in rtc_sid_counselor), None)
                _log_video_call(client_id, counselor_id, role)
        else:
            _notify_incoming_call(client_id, role)

    def _relay(event, data, field):
        client_id = _rtc_client_id(data)
        if client_id is None or rtc_sid_room.get(request.sid) != client_id:
            emit('rtc_error', {'msg': 'Join the consultation room before signaling.'})
            return
        payload = data.get(field)
        if not isinstance(payload, dict):
            emit('rtc_error', {'msg': f'Invalid {field} payload.'})
            return
        emit(event, {field: payload}, to=_rtc_room(client_id), include_self=False)

    @socketio.on('rtc_offer')
    def handle_rtc_offer(data):
        _relay('rtc_offer', data, 'sdp')

    @socketio.on('rtc_answer')
    def handle_rtc_answer(data):
        _relay('rtc_answer', data, 'sdp')

    @socketio.on('rtc_ice_candidate')
    def handle_rtc_ice(data):
        _relay('rtc_ice_candidate', data, 'candidate')

    @socketio.on('rtc_leave')
    def handle_rtc_leave(data=None):
        _rtc_leave(request.sid)

    @socketio.on('disconnect')
    def handle_rtc_disconnect(*args):
        _rtc_leave(request.sid)
