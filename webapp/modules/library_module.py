from flask import Blueprint, request, jsonify, render_template, redirect, url_for, session
from datetime import datetime
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    check_appointment_access, perform_live_system_probe, risk_analyzer_model,
    SERVER_START_TIME, encrypt_text, decrypt_text, is_encrypted
)

library_bp = Blueprint('library_module', __name__)


def _is_safe_link(url):
    """Resource links must be web addresses; '#' or empty means 'no link'.
    Anything else (javascript:, data:, file:) could run code when clicked."""
    url = (url or '').strip()
    if url in ('', '#'):
        return True
    return url.lower().startswith(('http://', 'https://'))


# Library categories suggested for each risk tier (falls back to the newest resources)
RECOMMENDED_CATEGORIES = {
    'Minimal': ['Therapy'],
    'Mild': ['Therapy', 'Anxiety'],
    'Moderate': ['Anxiety', 'Therapy'],
    'Severe': ['Depression', 'Anxiety'],
}

# ==========================================
# 8. AUTOMATED RESOURCE LIBRARY MODULE
# ==========================================

@library_bp.route('/library')
@login_required
def library():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM ResourceLibrary ORDER BY lib_created_time DESC")
            resources = [dict(row) for row in cur.fetchall()]
        return render_template('library.html', resources=resources)
    finally:
        conn.close()

@library_bp.route('/api/library', methods=['GET'])
@login_required
def api_get_library():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM ResourceLibrary ORDER BY lib_created_time DESC")
            resources = [dict(row) for row in cur.fetchall()]
        return jsonify({'status': 'success', 'resources': resources})
    finally:
        conn.close()

@library_bp.route('/api/library/add', methods=['POST'])
@roles_required('admin', 'counselor')
def add_library_resource():
    data = request.json or {}
    title = (data.get('title') or '').strip()
    category = (data.get('category') or 'General Well-being').strip()
    lib_type = (data.get('lib_type') or data.get('type') or 'Article').strip()
    description = (data.get('description') or '').strip()
    image_url = (data.get('image_url') or 'https://images.unsplash.com/photo-1544367567-0f2fcb009e0b?auto=format&fit=crop&q=80&w=600').strip()
    file_path = (data.get('file_path') or '#').strip()
    user_id = session.get('user_id')
    
    if not title:
        return jsonify({'status': 'error', 'message': 'Resource title is required.'}), 400
    if len(title) > 255:
        return jsonify({'status': 'error', 'message': 'Resource title cannot exceed 255 characters.'}), 400
    if len(category) > 100:
        return jsonify({'status': 'error', 'message': 'Category cannot exceed 100 characters.'}), 400
    if len(lib_type) > 50:
        return jsonify({'status': 'error', 'message': 'Resource type cannot exceed 50 characters.'}), 400
    if len(description) > 3000:
        return jsonify({'status': 'error', 'message': 'Description cannot exceed 3,000 characters.'}), 400
    if len(image_url) > 500:
        return jsonify({'status': 'error', 'message': 'Image URL cannot exceed 500 characters.'}), 400
    if len(file_path) > 500:
        return jsonify({'status': 'error', 'message': 'File path cannot exceed 500 characters.'}), 400
    if not _is_safe_link(file_path) or not _is_safe_link(image_url):
        return jsonify({'status': 'error', 'message': 'Links must start with http:// or https://.'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO ResourceLibrary (user_id, lib_title, lib_category, lib_type, lib_description, lib_file_path, lib_image_url)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (user_id, title, category, lib_type, description, file_path, image_url))
            lib_id = cur.lastrowid
        conn.commit()
        return jsonify({'status': 'success', 'lib_id': lib_id, 'message': 'Resource added to library.'}), 201
    except Exception:
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'Failed to save resource to database.'}), 500
    finally:
        conn.close()

@library_bp.route('/api/library/edit/<int:lib_id>', methods=['POST'])
@roles_required('admin', 'counselor')
def edit_library_resource(lib_id):
    user_role = (session.get('role') or session.get('user_role') or '').lower()
    user_id = session.get('user_id')
    data = request.json or {}

    title = (data.get('title') or '').strip() if data.get('title') is not None else None
    category = (data.get('category') or '').strip() if data.get('category') is not None else None
    lib_type = (data.get('lib_type') or data.get('type') or '').strip() if (data.get('lib_type') or data.get('type')) is not None else None
    description = (data.get('description') or '').strip() if data.get('description') is not None else None
    image_url = (data.get('image_url') or '').strip() if data.get('image_url') is not None else None
    file_path = (data.get('file_path') or '').strip() if data.get('file_path') is not None else None

    if title is not None:
        if not title:
            return jsonify({'status': 'error', 'message': 'Resource title cannot be empty.'}), 400
        if len(title) > 255:
            return jsonify({'status': 'error', 'message': 'Resource title cannot exceed 255 characters.'}), 400
    if category is not None and len(category) > 100:
        return jsonify({'status': 'error', 'message': 'Category cannot exceed 100 characters.'}), 400
    if lib_type is not None and len(lib_type) > 50:
        return jsonify({'status': 'error', 'message': 'Resource type cannot exceed 50 characters.'}), 400
    if description is not None and len(description) > 3000:
        return jsonify({'status': 'error', 'message': 'Description cannot exceed 3,000 characters.'}), 400
    if image_url is not None and len(image_url) > 500:
        return jsonify({'status': 'error', 'message': 'Image URL cannot exceed 500 characters.'}), 400
    if file_path is not None and len(file_path) > 500:
        return jsonify({'status': 'error', 'message': 'File path cannot exceed 500 characters.'}), 400
    if (file_path is not None and not _is_safe_link(file_path)) or (image_url is not None and not _is_safe_link(image_url)):
        return jsonify({'status': 'error', 'message': 'Links must start with http:// or https://.'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM ResourceLibrary WHERE lib_id = %s", (lib_id,))
            resource = cur.fetchone()
            if not resource:
                return jsonify({'status': 'error', 'message': 'Resource not found.'}), 404

            # Object-level ownership check: Only creator or admin can modify
            if user_role != 'admin' and resource['user_id'] != user_id:
                return jsonify({'status': 'error', 'message': 'Unauthorized. You can only modify resources you authored.'}), 403

            new_title = title if title is not None else resource['lib_title']
            new_cat = category if category is not None else resource['lib_category']
            new_type = lib_type if lib_type is not None else resource['lib_type']
            new_desc = description if description is not None else resource['lib_description']
            new_img = image_url if image_url is not None else resource['lib_image_url']
            new_file = file_path if file_path is not None else resource['lib_file_path']

            cur.execute("""
                UPDATE ResourceLibrary 
                SET lib_title = %s, lib_category = %s, lib_type = %s, lib_description = %s, lib_image_url = %s, lib_file_path = %s
                WHERE lib_id = %s
            """, (new_title, new_cat, new_type, new_desc, new_img, new_file, lib_id))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Resource updated successfully.'})
    except Exception:
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'Failed to update resource.'}), 500
    finally:
        conn.close()

@library_bp.route('/api/library/delete/<int:lib_id>', methods=['POST', 'DELETE'])
@roles_required('admin', 'counselor')
def delete_library_resource(lib_id):
    user_role = (session.get('role') or session.get('user_role') or '').lower()
    user_id = session.get('user_id')

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM ResourceLibrary WHERE lib_id = %s", (lib_id,))
            resource = cur.fetchone()
            if not resource:
                return jsonify({'status': 'error', 'message': 'Resource not found.'}), 404

            # Ownership check: Only creator or admin can delete
            if user_role != 'admin' and resource['user_id'] != user_id:
                return jsonify({'status': 'error', 'message': 'Unauthorized. You can only delete resources you authored.'}), 403

            cur.execute("DELETE FROM ResourceLibrary WHERE lib_id = %s", (lib_id,))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Resource deleted successfully.'})
    except Exception:
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'Failed to delete resource.'}), 500
    finally:
        conn.close()

@library_bp.route('/api/library/recommended', methods=['GET'])
@login_required
def get_recommended_resources():
    client_id = session.get('client_id')
    risk_level = 'Minimal'
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if client_id:
                cur.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (client_id,))
                row = cur.fetchone()
                if row and row.get('client_risk_level'):
                    risk_level = row['client_risk_level']
                    
            categories = RECOMMENDED_CATEGORIES.get(risk_level, ['Therapy'])
            placeholders = ', '.join(['%s'] * len(categories))
            # Primary category first, then the next one, newest first within each
            cur.execute(f"""
                SELECT * FROM ResourceLibrary
                WHERE lib_category IN ({placeholders})
                ORDER BY FIELD(lib_category, {placeholders}), lib_created_time DESC
                LIMIT 4
            """, (*categories, *categories))
            recommended = [dict(r) for r in cur.fetchall()]
            if not recommended:
                cur.execute("SELECT * FROM ResourceLibrary ORDER BY lib_created_time DESC LIMIT 4")
                recommended = [dict(r) for r in cur.fetchall()]
        return jsonify({'status': 'success', 'recommended': recommended})  # the level itself is not sent to the client
    finally:
        conn.close()
