"""
MindVision - Counselor Triage Module
====================================
Manages the two-phase clinical triage workflow:
  - Phase 1: Pre-Vital algorithmic risk assessment & intake triage queue.
  - Phase 2: Post-Vital clinical validation, behavioral observations, and manual overrides.
Enforces strict caseload authorization, atomic concurrency controls, clinical history preservation,
and AES-256-GCM data encryption.
"""

import re
from datetime import datetime
from flask import Blueprint, request, jsonify, session, current_app, render_template, redirect, url_for
from modules.common import (
    get_db, roles_required, check_client_access, check_assigned_counselor_access,
    check_consultation_access, resolve_assigned_counselor, client_left_counselor, CLOSED_TRIAGE_SQL,
    CLOSED_TRIAGE_STATUSES, log_triage_event, case_consultation, CONSULTATION_RULE, log_record_access
)
from backend.alert_service import alert_case
from backend.crypto_service import encrypt_text, decrypt_text, is_encrypted
from backend.clinical_standards import level_reference, MODEL_TYPES

# What each level of each of the 8 issues means (standard, typical behaviour, questionnaire bands), written from
# the standards engine's own rules; shown when a counselor points at a probability bar on the client record.
LEVEL_REFERENCE = level_reference()

triage_bp = Blueprint('triage_module', __name__)

# Levels a counselor can set by hand, in Phase 2 validation or re-classification.
# Minimal is not offered: it only comes from automated screening.
COUNSELOR_LEVELS = ('Mild', 'Moderate', 'Severe')
# Statuses in which an unowned case can still be accepted by a counselor (see accept_client)
ACCEPTABLE_TRIAGE_STATUSES = ('Pending', 'Pending Validation')
# Types a counselor can confirm in Phase 2: the profiling model's outputs (Normal + the 8 issues)
CONFIRMABLE_TYPES = tuple(MODEL_TYPES)


def _validate_notes(val, max_length=5000, required=False, field_name='Notes'):
    """Validates note string input for correct data type, maximum length, and presence."""
    if val is None:
        if required:
            return None, f"{field_name} is required."
        return '', None
    if not isinstance(val, str):
        return None, f"{field_name} must be a text string."
    cleaned = val.strip()
    if required and not cleaned:
        return None, f"{field_name} cannot be empty."
    if len(cleaned) > max_length:
        return None, f"{field_name} exceeds the maximum length of {max_length} characters."
    return cleaned, None


def _get_authorized_triage(cur, triage_id, require_counselor_assignment=True):
    """
    Retrieves a triage record and enforces role & ownership authorization:
      - Validates that the record exists.
      - Rejects modifications on archived records.
      - Admins have access to all active records.
      - Counselors must have caseload access to the client.
      - If require_counselor_assignment=True, the record must be assigned to the current counselor.
    Returns (triage_row, error_response_tuple).
    """
    cur.execute("""
        SELECT triage_id, client_id, counselor_id, risk_profile_id,
               triage_phase, triage_pre_vital_priority, triage_post_vital_priority,
               triage_priority, triage_notes, triage_vital_notes, triage_status,
               triage_reviewed_at, triage_validated_at, triage_validated_by
        FROM TriageRecord 
        WHERE triage_id = %s
    """, (triage_id,))
    triage = cur.fetchone()
    if not triage:
        return None, (jsonify({'error': 'Triage record not found.'}), 404)

    if triage.get('triage_status') in CLOSED_TRIAGE_STATUSES:
        return None, (jsonify({'error': 'Closed (archived or transferred) triage records cannot be modified.'}), 409)

    role = (session.get('role') or '').lower()
    if role == 'counselor':
        counselor_id = session.get('counselor_id')
        if not counselor_id:
            return None, (jsonify({'error': 'Unauthorized: Counselor profile not found.'}), 403)

        # 1. Caseload access validation
        if not check_client_access(triage['client_id'], allow_unassigned_intake=True):
            return None, (jsonify({'error': 'Unauthorized: Caseload access restricted.'}), 403)

        # 2. Record assignment ownership validation
        if triage['counselor_id'] is not None and triage['counselor_id'] != counselor_id:
            return None, (jsonify({'error': 'Unauthorized: This triage record is assigned to another counselor.'}), 403)

        if require_counselor_assignment and triage['counselor_id'] is None:
            return None, (jsonify({'error': 'Unauthorized: Case must be accepted by a counselor before performing this action.'}), 403)

    return triage, None


# =========================================================================
# 1. TRIAGE QUEUE LISTING
# =========================================================================

@triage_bp.route('/api/triage_list', methods=['GET'])
@roles_required('counselor', 'admin')
def triage_list():
    """
    Returns the two-phase triage client queue.
    - Consolidates to exactly one active/latest triage record per client to prevent duplicates.
    - Admins see all clients and their triage status.
    - Counselors see clients assigned to them and unassigned pending intakes awaiting assignment.
    - Strictly prevents cross-counselor exposure of sensitive clinical notes.
    """
    role = (session.get('role') or '').lower()
    counselor_id = session.get('counselor_id')

    conn = get_db()
    try:
        with conn.cursor() as cur:
            if role == 'admin':
                cur.execute("""
                    SELECT c.client_id, u.user_full_name as client_name, u.user_email as client_email,
                           IFNULL(u.user_account_status, 'Active') as account_status,
                           c.client_risk_level,
                           IFNULL(t.triage_status, 'Not Assessed') as user_triage_status,
                           t.triage_id, t.triage_notes, t.counselor_id as triage_counselor_id,
                           IFNULL(t.triage_phase, 'Phase 1: Pre-Vital') as triage_phase,
                           IFNULL(t.triage_pre_vital_priority, c.client_risk_level) as triage_pre_vital_priority,
                           t.triage_post_vital_priority,
                           t.triage_vital_notes, t.triage_confirmed_type,
                           t.triage_reviewed_at,
                           t.triage_validated_at,
                           EXISTS (SELECT 1 FROM SafetyPlan sp WHERE sp.client_id = c.client_id) AS has_safety_plan
                    FROM Client c 
                    JOIN User u ON c.user_id = u.user_id
                    LEFT JOIN TriageRecord t ON t.triage_id = (
                        SELECT t2.triage_id 
                        FROM TriageRecord t2 
                        WHERE t2.client_id = c.client_id 
                        ORDER BY 
                            CASE WHEN t2.triage_status IN ('Pending', 'Pending Validation', 'Accepted') THEN 1 ELSE 2 END,
                            t2.triage_id DESC 
                        LIMIT 1
                    )
                    ORDER BY 
                        CASE IFNULL(t.triage_phase, 'Phase 1: Pre-Vital') WHEN 'Phase 1: Pre-Vital' THEN 1 ELSE 2 END,
                        CASE c.client_risk_level WHEN 'Severe' THEN 1 WHEN 'Moderate' THEN 2 WHEN 'Mild' THEN 3 ELSE 4 END, 
                        c.client_id ASC
                """)
            else:
                cur.execute(f"""
                    SELECT c.client_id, u.user_full_name as client_name, u.user_email as client_email,
                           IFNULL(u.user_account_status, 'Active') as account_status,
                           c.client_risk_level,
                           IFNULL(t.triage_status, 'Not Assessed') as user_triage_status,
                           t.triage_id, t.triage_notes, t.counselor_id as triage_counselor_id,
                           IFNULL(t.triage_phase, 'Phase 1: Pre-Vital') as triage_phase,
                           IFNULL(t.triage_pre_vital_priority, c.client_risk_level) as triage_pre_vital_priority,
                           t.triage_post_vital_priority,
                           t.triage_vital_notes, t.triage_confirmed_type,
                           t.triage_reviewed_at,
                           t.triage_validated_at,
                           EXISTS (SELECT 1 FROM SafetyPlan sp WHERE sp.client_id = c.client_id) AS has_safety_plan
                    FROM Client c 
                    JOIN User u ON c.user_id = u.user_id
                    JOIN TriageRecord t ON t.triage_id = (
                        SELECT t2.triage_id 
                        FROM TriageRecord t2 
                        WHERE t2.client_id = c.client_id 
                        ORDER BY 
                            CASE WHEN t2.triage_status IN ('Pending', 'Pending Validation', 'Accepted') THEN 1 ELSE 2 END,
                            t2.triage_id DESC 
                        LIMIT 1
                    )
                    WHERE (t.counselor_id = %s
                           OR (t.triage_status IN ('Pending', 'Pending Validation') AND t.counselor_id IS NULL
                               -- the shared intake of a client who changed counselor is not offered
                               -- back to the counselor they left
                               AND NOT EXISTS (SELECT 1 FROM TriageRecord tx
                                               WHERE tx.client_id = c.client_id AND tx.counselor_id = %s
                                                 AND tx.triage_status = 'Transferred')))
                      -- Counselors see only open cases of active accounts: archived or transferred cases
                      -- have ended, and suspended or deactivated clients cannot be helped through the system
                      AND t.triage_status NOT IN {CLOSED_TRIAGE_SQL}
                      AND IFNULL(u.user_account_status, 'Active') = 'Active'
                    ORDER BY
                        CASE IFNULL(t.triage_phase, 'Phase 1: Pre-Vital') WHEN 'Phase 1: Pre-Vital' THEN 1 ELSE 2 END,
                        CASE c.client_risk_level WHEN 'Severe' THEN 1 WHEN 'Moderate' THEN 2 WHEN 'Mild' THEN 3 ELSE 4 END,
                        c.client_id ASC
                """, (counselor_id, counselor_id))

            rows = cur.fetchall()

            clients = []
            for row in rows:
                c_dict = dict(row)
                c_dict['triage_notes'] = decrypt_text(c_dict.get('triage_notes'))
                c_dict['triage_vital_notes'] = decrypt_text(c_dict.get('triage_vital_notes'))
                c_dict['triage_confirmed_type'] = decrypt_text(c_dict.get('triage_confirmed_type')) or None
                # Phase 2 is offered only on an open Phase 1 case owned by this counselor (any owner for an
                # admin) once that counselor has consulted the client (case_consultation)
                c_dict['can_validate'] = False
                c_dict['needs_consultation'] = False
                owner = c_dict.get('triage_counselor_id')
                # Triage notes and the video call need an accepted case: an intake nobody owns is review-only
                # (the notes route answers 403 and the video page redirects until the case is accepted)
                c_dict['owns_case'] = bool(owner) and (role == 'admin' or owner == counselor_id)
                if (c_dict.get('triage_id') and owner
                        and 'Phase 1' in (c_dict.get('triage_phase') or '')
                        and c_dict.get('user_triage_status') not in CLOSED_TRIAGE_STATUSES
                        and (role == 'admin' or owner == counselor_id)):
                    consult = case_consultation(cur, {'triage_id': c_dict['triage_id'], 'client_id': c_dict['client_id'],
                                                      'counselor_id': owner,
                                                      'triage_reviewed_at': c_dict.get('triage_reviewed_at')})
                    c_dict['can_validate'] = consult['consulted']
                    c_dict['needs_consultation'] = not consult['consulted']
                clients.append(c_dict)

        return jsonify({'clients': clients})
    except Exception as e:
        current_app.logger.exception(f"Failed to fetch triage list: {e}")
        return jsonify({'error': 'Unable to retrieve triage list at this time.'}), 500
    finally:
        conn.close()


# =========================================================================
# 2. UPDATE TRIAGE OBSERVATION NOTES
# =========================================================================

@triage_bp.route('/api/triage/<int:triage_id>/notes', methods=['POST'])
@roles_required('admin', 'counselor')
def update_triage_notes(triage_id):
    """
    Saves clinical triage observation notes.
    Validates input length, enforces counselor assignment, and stores notes encrypted with AES-256-GCM.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A valid JSON object is required.'}), 400

    notes, err = _validate_notes(data.get('notes'), max_length=5000, required=False, field_name='Observation notes')
    if err:
        return jsonify({'error': err}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            triage_row, err_resp = _get_authorized_triage(cur, triage_id, require_counselor_assignment=True)
            if err_resp:
                return err_resp

            enc_notes = encrypt_text(notes) if notes else ''
            cur.execute("""
                UPDATE TriageRecord 
                SET triage_notes = %s, 
                    triage_reviewed_at = NOW() 
                WHERE triage_id = %s
            """, (enc_notes, triage_id))
            # The case keeps only the latest text, so the timeline records who changed it and what they wrote
            if notes != (decrypt_text(triage_row.get('triage_notes')) or ''):
                log_triage_event(cur, triage_row['client_id'], triage_id, 'Notes updated', session.get('user_id'),
                                 notes=notes or 'Triage notes cleared.')

        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'Triage observation saved successfully.'
        })
    except Exception as e:
        conn.rollback()
        current_app.logger.exception(f"Failed to update triage notes for triage_id={triage_id}: {e}")
        return jsonify({'error': 'Unable to save triage notes at this time.'}), 500
    finally:
        conn.close()


# =========================================================================
# 3. PHASE 2: POST-VITAL ASSESSMENT VALIDATION
# =========================================================================

@triage_bp.route('/api/triage/<int:triage_id>/validate_phase2', methods=['POST'])
@roles_required('admin', 'counselor')
def validate_phase2_triage(triage_id):
    """
    Two-Phase Triage: Clinician completes Phase 2 (Post-Vital Assessment).
    Validates the consultation observations and clinical notes, preserves Phase 1 notes, and updates dynamic clinical priority.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A valid JSON object is required.'}), 400

    validated_priority = data.get('validated_priority')  # no default: the counselor always chooses the level
    # Validate type and set membership
    if not isinstance(validated_priority, str) or validated_priority not in COUNSELOR_LEVELS:
        return jsonify({'error': f"Invalid clinical priority. Allowed values: {', '.join(COUNSELOR_LEVELS)}."}), 400

    # The counselor confirms the type of issue as well as the level (Normal or one of the 8 issues)
    confirmed_type = data.get('confirmed_type')
    if not isinstance(confirmed_type, str) or confirmed_type not in CONFIRMABLE_TYPES:
        return jsonify({'error': f"Choose the confirmed type of issue: {', '.join(CONFIRMABLE_TYPES)}."}), 400

    vital_notes, v_err = _validate_notes(data.get('vital_notes'), max_length=5000, required=False, field_name='Vital notes')
    if v_err:
        return jsonify({'error': v_err}), 400

    clinical_notes, c_err = _validate_notes(data.get('clinical_notes'), max_length=5000, required=True, field_name='Safety rationale and treatment plan')
    if c_err:
        return jsonify({'error': c_err}), 400

    acting_user_id = session.get('user_id')
    if not acting_user_id:
        return jsonify({'error': 'Authentication required.'}), 401

    conn = get_db()
    try:
        with conn.cursor() as cur:
            triage_row, err_resp = _get_authorized_triage(cur, triage_id, require_counselor_assignment=True)
            if err_resp:
                return err_resp

            # Phase 2 follows a consultation: the case's counselor must have consulted the client after the
            # case was assigned to them (and after its latest raise or validation). Admins act on the same rule.
            if triage_row.get('counselor_id') is None:
                return jsonify({'error': 'A counselor must accept this case and consult the client before Phase 2 validation.'}), 409
            consultation = case_consultation(cur, triage_row)
            if not consultation['consulted']:
                return jsonify({'error': f"Consult the client before Phase 2 validation: {CONSULTATION_RULE}, "
                                         f"after the case was assigned or last changed.",
                                'needs_consultation': True}), 409

            client_id = triage_row['client_id']

            # Preserve Phase 1 clinical notes so they are not lost upon Phase 2 completion
            existing_notes = decrypt_text(triage_row.get('triage_notes')) or ''
            if existing_notes and clinical_notes and clinical_notes != existing_notes:
                combined_notes = f"{existing_notes}\n\n[Phase 2 Clinical Validation Notes]:\n{clinical_notes}"
            else:
                combined_notes = clinical_notes or existing_notes

            enc_vital_notes = encrypt_text(vital_notes) if vital_notes else ''
            enc_clinical_notes = encrypt_text(combined_notes) if combined_notes else ''

            cur.execute("""
                UPDATE TriageRecord SET 
                    triage_phase = 'Phase 2: Post-Vital',
                    triage_post_vital_priority = %s,
                    triage_priority = %s,
                    triage_vital_notes = %s,
                    triage_notes = %s,
                    triage_status = 'Validated',
                    triage_validated_at = NOW(),
                    triage_reviewed_at = NOW(),
                    triage_validated_by = %s,
                    triage_confirmed_type = %s
                WHERE triage_id = %s
            """, (validated_priority, validated_priority, enc_vital_notes, enc_clinical_notes, acting_user_id,
                  encrypt_text(confirmed_type), triage_id))
            log_triage_event(cur, client_id, triage_id, 'Phase 2 validated', acting_user_id,
                             from_level=triage_row.get('triage_priority') or triage_row.get('triage_pre_vital_priority'),
                             to_level=validated_priority, notes=clinical_notes, vital_notes=vital_notes,
                             confirmed_type=confirmed_type)

            # A result that arrives after a case was accepted opens a new case. This validation covers the older
            # cases this counselor still had open for the client, so nobody validates the same client twice
            cur.execute("""
                SELECT triage_id, triage_priority FROM TriageRecord
                WHERE client_id = %s AND counselor_id = %s AND triage_id < %s
                  AND triage_status IN ('Pending', 'Pending Validation', 'Accepted')
                FOR UPDATE
            """, (client_id, triage_row['counselor_id'], triage_id))
            for older in cur.fetchall():
                cur.execute("UPDATE TriageRecord SET triage_status = 'Archived', triage_reviewed_at = NOW() WHERE triage_id = %s",
                            (older['triage_id'],))
                log_triage_event(cur, client_id, older['triage_id'], 'Archived', acting_user_id,
                                 from_level=older['triage_priority'],
                                 notes='Closed by the Phase 2 validation of the newer case.')

            # Synchronize client profile dynamic risk level with clinician's validated priority
            cur.execute("""
                UPDATE Client 
                SET client_risk_level = %s, 
                    client_triage_notes = %s 
                WHERE client_id = %s
            """, (validated_priority, enc_clinical_notes, client_id))

        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'Phase 2 Post-Vital triage validation completed successfully.',
            'triage_id': triage_id,
            'client_id': client_id,
            'triage_phase': 'Phase 2: Post-Vital',
            'validated_priority': validated_priority,
            'confirmed_type': confirmed_type,
            'consultation': consultation['how']
        })
    except Exception as e:
        conn.rollback()
        current_app.logger.exception(f"Failed to validate Phase 2 triage for triage_id={triage_id}: {e}")
        return jsonify({'error': 'Unable to complete Phase 2 validation at this time.'}), 500
    finally:
        conn.close()


# =========================================================================
# 4. MANUAL CLINICAL OVERRIDE / RISK RECLASSIFICATION
# =========================================================================

@triage_bp.route('/api/triage/reclassify/<int:client_id>', methods=['POST'])
@roles_required('admin', 'counselor')
def reclassify_patient_risk(client_id):
    """
    Performs a clinical override of a patient's risk priority.
    - Restricts to authorized counselor or administrator.
    - Requires counselors to have accepted the case first (cannot bypass case acceptance).
    - Refuses a case still in Phase 1: that goes through Phase 2 validation (consultation and confirmed type).
    - Preserves clinical assessment history and previous risk priorities.
    - Sets triage_validated_by with the clinician's user_id for auditability.
    """
    role = (session.get('role') or '').lower()
    counselor_id = session.get('counselor_id')
    acting_user_id = session.get('user_id')

    if not acting_user_id:
        return jsonify({'error': 'Authentication required.'}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A valid JSON object is required.'}), 400

    new_risk = data.get('risk_level')  # no default: the counselor always chooses the level
    # Validate type and set membership
    if not isinstance(new_risk, str) or new_risk not in COUNSELOR_LEVELS:
        return jsonify({'error': f"Invalid risk level. Allowed values: {', '.join(COUNSELOR_LEVELS)}."}), 400

    notes, err = _validate_notes(data.get('notes'), max_length=5000, required=True, field_name='Reason for the change')
    if err:
        return jsonify({'error': err}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # 1. Verify client existence
            cur.execute("SELECT client_id, client_risk_level, client_triage_notes FROM Client WHERE client_id = %s", (client_id,))
            client_row = cur.fetchone()
            if not client_row:
                return jsonify({'error': 'Client not found.'}), 404

            # 2. Caseload access validation for counselors
            if role == 'counselor':
                if not counselor_id or not check_client_access(client_id):
                    return jsonify({'error': 'Unauthorized: Caseload access restricted.'}), 403

            # 3. Find the active, non-archived triage record for this patient
            cur.execute("""
                SELECT triage_id, counselor_id, triage_status, triage_phase,
                       triage_pre_vital_priority, triage_post_vital_priority,
                       triage_priority, triage_notes, triage_vital_notes
                FROM TriageRecord 
                WHERE client_id = %s AND triage_status NOT IN ('Archived', 'Transferred')
                ORDER BY triage_id DESC 
                LIMIT 1
            """, (client_id,))
            active_triage = cur.fetchone()

            # 4. Enforce counselor assignment (cannot bypass acceptance)
            if role == 'counselor':
                if not active_triage:
                    return jsonify({'error': 'No active triage record found for this client.'}), 404

                if active_triage['counselor_id'] is None:
                    return jsonify({'error': 'Unauthorized: You must accept this client case before performing a clinical risk reclassification.'}), 403

                if active_triage['counselor_id'] != counselor_id:
                    return jsonify({'error': 'Unauthorized: This triage record is assigned to another counselor.'}), 403

            # 4b. Re-classification changes the level of a validated case. A case still in Phase 1 is confirmed
            #     through Phase 2 validation, which needs a consultation and the confirmed type of issue.
            if active_triage and 'Phase 1' in (active_triage.get('triage_phase') or 'Phase 1'):
                return jsonify({'error': 'This case is still in Phase 1. Consult the client and complete Phase 2 '
                                         'validation first; re-classification changes the level of a validated case.'}), 409

            # 5. Preserve clinical history and previous risk priorities
            existing_notes = decrypt_text(active_triage.get('triage_notes')) if active_triage else ''
            # An admin may re-classify a client with no open case, so active_triage can be None here
            open_case = active_triage or {}
            prev_priority = (open_case.get('triage_post_vital_priority') or
                             open_case.get('triage_priority') or
                             client_row.get('client_risk_level') or 'Unknown')

            override_log = f"[Clinical Override by User #{acting_user_id} | Previous Priority: {prev_priority} -> New Priority: {new_risk}]: {notes}"
            combined_notes = f"{existing_notes}\n\n{override_log}" if existing_notes else override_log
            enc_notes = encrypt_text(combined_notes)

            # 6. Update client profile risk level
            cur.execute("""
                UPDATE Client 
                SET client_risk_level = %s, 
                    client_triage_notes = %s 
                WHERE client_id = %s
            """, (new_risk, enc_notes, client_id))

            # 7. Update active triage record (preserving original triage_pre_vital_priority!)
            history_triage_id = active_triage['triage_id'] if active_triage else None
            if active_triage:
                cur.execute("""
                    UPDATE TriageRecord SET 
                        triage_phase = 'Phase 2: Post-Vital',
                        triage_post_vital_priority = %s,
                        triage_priority = %s, 
                        triage_notes = %s, 
                        triage_status = 'Validated',
                        triage_reviewed_at = NOW(),
                        triage_validated_at = NOW(),
                        triage_validated_by = %s
                    WHERE triage_id = %s
                """, (new_risk, new_risk, enc_notes, acting_user_id, active_triage['triage_id']))
            else:
                cur.execute("""
                    INSERT INTO TriageRecord (
                        client_id, counselor_id, triage_phase,
                        triage_pre_vital_priority, triage_post_vital_priority, triage_priority,
                        triage_notes, triage_status, triage_reviewed_at, triage_validated_at, triage_validated_by
                    ) VALUES (%s, %s, 'Phase 2: Post-Vital', %s, %s, %s, %s, 'Validated', NOW(), NOW(), %s)
                """, (client_id, counselor_id, new_risk, new_risk, new_risk, enc_notes, acting_user_id))
                history_triage_id = cur.lastrowid
            log_triage_event(cur, client_id, history_triage_id, 'Re-classified', acting_user_id,
                             from_level=prev_priority, to_level=new_risk, notes=notes)

        conn.commit()
        return jsonify({
            'status': 'success',
            'new_risk_level': new_risk,
            'triage_phase': 'Phase 2: Post-Vital',
            'message': 'Risk level reclassified successfully.'
        })
    except Exception as e:
        conn.rollback()
        current_app.logger.exception(f"Failed to reclassify risk for client_id={client_id}: {e}")
        return jsonify({'error': 'Unable to reclassify patient risk at this time.'}), 500
    finally:
        conn.close()


# =========================================================================
# 5. ARCHIVE TRIAGE ALERT
# =========================================================================

@triage_bp.route('/api/triage/archive/<int:triage_id>', methods=['POST', 'DELETE'])
@roles_required('admin', 'counselor')
def archive_triage_alert(triage_id):
    """
    Archives a completed or inactive triage record.
    Enforces authorization to ensure counselors only archive records in their caseload.
    """
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Counselors may only archive cases assigned to them; unassigned intakes are admin-only.
            triage_row, err_resp = _get_authorized_triage(cur, triage_id, require_counselor_assignment=True)
            if err_resp:
                return err_resp

            # A Severe case must be clinically validated (Phase 2) before it can leave the queue.
            if (triage_row.get('triage_priority') == 'Severe'
                    and triage_row.get('triage_status') != 'Validated'):
                return jsonify({'error': 'Complete Phase 2 validation before archiving a Severe case.'}), 409

            existing_notes = decrypt_text(triage_row.get('triage_notes')) or ''
            stamp = datetime.now().strftime('%Y-%m-%d %H:%M')
            archive_note = f"[{stamp}] Case archived by User #{session.get('user_id')}."
            notes = f"{existing_notes}\n{archive_note}" if existing_notes else archive_note

            cur.execute("""
                UPDATE TriageRecord
                SET triage_status = 'Archived',
                    triage_notes = %s,
                    triage_reviewed_at = NOW()
                WHERE triage_id = %s
            """, (encrypt_text(notes), triage_id))
            log_triage_event(cur, triage_row['client_id'], triage_id, 'Archived', session.get('user_id'),
                             from_level=triage_row.get('triage_priority'))

        conn.commit()
        return jsonify({'status': 'success', 'message': 'Triage alert archived.'})
    except Exception as e:
        conn.rollback()
        current_app.logger.exception(f"Failed to archive triage_id={triage_id}: {e}")
        return jsonify({'error': 'Unable to archive triage record at this time.'}), 500
    finally:
        conn.close()


# =========================================================================
# 6. ATOMIC CLIENT CASE ACCEPTANCE
# =========================================================================

@triage_bp.route('/api/accept_client/<int:client_id>', methods=['POST'])
@roles_required('counselor')
def accept_client(client_id):
    """
    Atomic counselor case acceptance.
    - Restricts acceptance to exactly one target pending intake record.
    - Prevents race conditions using an atomic conditional UPDATE query.
    - Supports both 'Pending' and 'Pending Validation' intake statuses.
    - Assigns caseload and issues client notification (sessions are booked separately).
    """
    counselor_id = session.get('counselor_id')
    if not counselor_id:
        return jsonify({'error': 'Counselor profile not initialized.'}), 400

    data = request.get_json(silent=True) or {}
    specific_triage_id = data.get('triage_id') if isinstance(data, dict) else None

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # 1. Identify the single target pending intake triage record
            if specific_triage_id:
                cur.execute("""
                    SELECT triage_id, counselor_id, triage_status 
                    FROM TriageRecord 
                    WHERE triage_id = %s AND client_id = %s
                """, (specific_triage_id, client_id))
            else:
                cur.execute("""
                    SELECT triage_id, counselor_id, triage_status 
                    FROM TriageRecord 
                    WHERE client_id = %s 
                      AND triage_status IN ('Pending', 'Pending Validation')
                    ORDER BY triage_id DESC 
                    LIMIT 1
                """, (client_id,))

            target = cur.fetchone()
            if not target:
                return jsonify({'error': 'No pending intake triage record found for this client.'}), 404

            cur.execute("""
                SELECT IFNULL(u.user_account_status, 'Active') AS account_status
                FROM Client c JOIN User u ON u.user_id = c.user_id WHERE c.client_id = %s
            """, (client_id,))
            acct = cur.fetchone()
            if not acct or acct['account_status'] != 'Active':
                return jsonify({'error': "This client's account is not active, so the case cannot be accepted."}), 409
            if target['counselor_id'] is None and client_left_counselor(cur, client_id, counselor_id):
                return jsonify({'error': 'This client chose to change from you to another counselor, so their case is offered to other counselors.'}), 403

            if target['counselor_id'] == counselor_id:
                # Idempotent: already accepted by this counselor
                return jsonify({'status': 'success', 'message': 'Client already accepted in your caseload.'})

            if target['counselor_id'] is not None:
                return jsonify({'error': 'This client case has already been accepted by another counselor.'}), 409

            if target['triage_status'] not in ('Pending', 'Pending Validation'):
                return jsonify({'error': 'Triage record is not in an eligible pending state for acceptance.'}), 409

            target_triage_id = target['triage_id']

            # 2. Atomic conditional assignment targeting exactly ONE specific record
            cur.execute("""
                UPDATE TriageRecord 
                SET triage_status = 'Accepted', 
                    counselor_id = %s,
                    triage_reviewed_at = NOW()
                WHERE triage_id = %s 
                  AND counselor_id IS NULL 
                  AND triage_status IN ('Pending', 'Pending Validation')
            """, (counselor_id, target_triage_id))

            if cur.rowcount == 0:
                return jsonify({'error': 'This client case was just accepted by another counselor or is no longer available.'}), 409
            log_triage_event(cur, client_id, target_triage_id, 'Accepted', session.get('user_id'),
                             notes='Accepted from the Phase 1 intake queue.')

            # 3. The accepted triage case is the caseload link; the first session is booked
            #    separately (counselor invitation or client request), so no dateless placeholder.

            # 4. Notify the client
            cur.execute("SELECT user_id FROM Client WHERE client_id = %s", (client_id,))
            c_row = cur.fetchone()
            if c_row:
                cur.execute("""
                    INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                    VALUES (%s, 'Counselor Assigned', %s, 'Appointment')
                """, (c_row['user_id'], f"{session.get('user_name') or 'A counselor'} is now your counselor. "
                                        "You can message them or book a session from your overview."))

        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'Client case accepted and added to your active caseload.',
            'triage_id': target_triage_id,
            'client_id': client_id
        })
    except Exception as e:
        conn.rollback()
        current_app.logger.exception(f"Failed to accept client_id={client_id}: {e}")
        return jsonify({'error': 'Unable to accept client at this time. Please try again.'}), 500
    finally:
        conn.close()


# =========================================================================
# 7. CLIENT CHANGES COUNSELOR
# =========================================================================

@triage_bp.route('/api/client/change_counselor', methods=['POST'])
@roles_required('client')
def change_counselor():
    """
    The client leaves their current counselor. That counselor's open cases become 'Transferred'
    (their access ends) and sessions that have not started are cancelled. A new Phase 1 case,
    carrying the earlier case notes, goes to the shared intake queue, where any other counselor
    can accept it. The new counselor sees assessments, progress notes and case notes, but chat
    stays per (client, counselor) pair, so earlier conversations are not shown to them.
    """
    client_id = session.get('client_id')
    data = request.get_json(silent=True) or {}
    reason, err = _validate_notes(data.get('reason'), max_length=1000, required=False, field_name='Reason')
    if err:
        return jsonify({'error': err}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT client_id, user_id, client_risk_level FROM Client WHERE client_id = %s FOR UPDATE", (client_id,))
            client_row = cur.fetchone()
            if not client_row:
                return jsonify({'error': 'Client profile not found.'}), 404

            current_id = resolve_assigned_counselor(cur, client_id)
            if not current_id:
                return jsonify({'error': 'You do not have a counselor yet. Use "Book a session" to find one.'}), 400
            cur.execute("""
                SELECT c.user_id, u.user_full_name FROM Counselor c JOIN User u ON u.user_id = c.user_id
                WHERE c.counselor_id = %s
            """, (current_id,))
            old = cur.fetchone() or {}
            old_name = old.get('user_full_name') or f'Counselor #{current_id}'
            stamp = datetime.now().strftime('%Y-%m-%d %H:%M')

            # 1. Close the current counselor's open cases, keeping their notes for the next counselor
            cur.execute(f"""
                SELECT triage_id, triage_notes, triage_vital_notes, risk_profile_id
                FROM TriageRecord
                WHERE client_id = %s AND counselor_id = %s AND triage_status NOT IN {CLOSED_TRIAGE_SQL}
                ORDER BY triage_id
                FOR UPDATE
            """, (client_id, current_id))
            open_cases = cur.fetchall()
            history, last_profile_id = [], None
            for case in open_cases:
                notes = decrypt_text(case.get('triage_notes')) or ''
                vitals = decrypt_text(case.get('triage_vital_notes')) or ''
                if notes:
                    history.append(notes)
                if vitals:
                    history.append(f'Phase 2 observations: {vitals}')
                last_profile_id = case.get('risk_profile_id') or last_profile_id
                closing = f"{notes}\n[{stamp}] Client changed counselor; case transferred." if notes \
                    else f"[{stamp}] Client changed counselor; case transferred."
                cur.execute("""
                    UPDATE TriageRecord SET triage_status = 'Transferred', triage_notes = %s, triage_reviewed_at = NOW()
                    WHERE triage_id = %s
                """, (encrypt_text(closing), case['triage_id']))
            if not open_cases:
                # The link was an upcoming session only: still record that the client left this counselor
                cur.execute("""
                    INSERT INTO TriageRecord (client_id, counselor_id, triage_notes, triage_status, triage_reviewed_at)
                    VALUES (%s, %s, %s, 'Transferred', NOW())
                """, (client_id, current_id, encrypt_text(f"[{stamp}] Client changed counselor.")))

            # 2. Cancel sessions with that counselor that have not started yet
            cur.execute("""
                UPDATE Appointment SET appoint_status = 'Cancelled'
                WHERE client_id = %s AND counselor_id = %s
                  AND appoint_status IN ('Pending Counselor', 'Pending Client', 'Scheduled', 'Confirmed')
                  AND (appoint_date IS NULL
                       OR TIMESTAMP(appoint_date, COALESCE(appoint_start_time, '00:00:00')) > NOW())
            """, (client_id, current_id))
            cancelled = cur.rowcount

            # 3. New Phase 1 case in the shared intake queue, carrying the history forward
            level = client_row.get('client_risk_level') or 'Minimal'
            intake_note = f"[{stamp}] Client asked to change counselor (previous counselor: {old_name})."
            if reason:
                intake_note += f" Reason given by the client: {reason}"
            if history:
                intake_note += "\n\nNotes from the previous case:\n" + "\n\n".join(history)
            cur.execute("""
                INSERT INTO TriageRecord (
                    client_id, counselor_id, risk_profile_id, triage_phase,
                    triage_pre_vital_priority, triage_priority, triage_notes, triage_status, triage_reviewed_at
                ) VALUES (%s, NULL, %s, 'Phase 1: Pre-Vital', %s, %s, %s, 'Pending', NOW())
            """, (client_id, last_profile_id, level, level, encrypt_text(intake_note)))
            triage_id = cur.lastrowid
            log_triage_event(cur, client_id, triage_id, 'Counselor changed', client_row['user_id'], to_level=level,
                             notes=f"The client left {old_name}; the case is back in the shared Phase 1 queue."
                                   + (f" Reason given: {reason}" if reason else ''))

            # 4. Notifications
            if old.get('user_id'):
                msg = 'A client has chosen to continue with another counselor. Their case was transferred, so you no longer have access to it.'
                if cancelled:
                    msg += f' {cancelled} upcoming session(s) with them were cancelled.'
                cur.execute("""
                    INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                    VALUES (%s, 'Client changed counselor', %s, 'Triage')
                """, (old['user_id'], msg))
            # Not the counselor just left: their case is 'Transferred' now, so counselors_to_alert leaves them out
            alert_case(cur, client_id, None, triage_id, level, 'Client looking for a new counselor',
                       f'A client who changed counselor is waiting in the Phase 1 intake queue ({level} risk).')
            cur.execute("""
                INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                VALUES (%s, 'Counselor change requested', %s, 'System')
            """, (client_row['user_id'],
                  'Your case is now open to other counselors. You will be notified when a new counselor accepts it. '
                  'You can also book a session with a counselor of your choice.'))

        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'Your case is now open to other counselors. You will be notified when one accepts it.',
            'cancelled_sessions': cancelled
        })
    except Exception as e:
        conn.rollback()
        current_app.logger.exception(f"Failed to change counselor for client_id={client_id}: {e}")
        return jsonify({'error': 'Unable to change counselor at this time.'}), 500
    finally:
        conn.close()


# =========================================================================
# 8. TRIAGE HISTORY (TIMELINE)
# =========================================================================

@triage_bp.route('/api/triage/history/<int:client_id>', methods=['GET'])
@roles_required('counselor', 'admin')
def triage_history(client_id):
    """
    The client's triage timeline, newest first: Phase 1 events from screening, acceptance,
    Phase 2 validations (who, which level and type, vital and clinical notes), re-classifications
    (who, from and to, reason), archiving and counselor changes. Same access rule as the
    assessment history: the assigned counselor, a counselor reviewing an open intake, or an admin.
    """
    if not check_client_access(client_id, allow_unassigned_intake=True):
        return jsonify({'error': 'Unauthorized: Caseload access restricted.'}), 403
    log_record_access(client_id)
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT h.history_id, h.triage_id, h.history_action, h.history_from_level, h.history_to_level,
                       h.history_notes, h.history_vital_notes, h.history_confirmed_type, h.history_created_at,
                       u.user_full_name AS actor_name, u.user_role AS actor_role
                FROM TriageHistory h
                LEFT JOIN User u ON u.user_id = h.history_actor_id
                WHERE h.client_id = %s
                ORDER BY h.history_created_at DESC, h.history_id DESC
            """, (client_id,))
            rows = cur.fetchall()
        history = []
        for r in rows:
            history.append({
                'history_id': r['history_id'],
                'triage_id': r['triage_id'],
                'action': r['history_action'],
                'actor_name': r['actor_name'] or 'Automated screening',
                'actor_role': r['actor_role'] or 'System',
                'from_level': r['history_from_level'],
                'to_level': r['history_to_level'],
                'notes': decrypt_text(r['history_notes']) if r['history_notes'] else '',
                'vital_notes': decrypt_text(r['history_vital_notes']) if r['history_vital_notes'] else '',
                'confirmed_type': decrypt_text(r['history_confirmed_type']) if r['history_confirmed_type'] else '',
                'created_at': r['history_created_at'].strftime('%Y-%m-%d %H:%M') if r['history_created_at'] else '',
            })
        return jsonify({'status': 'success', 'history': history})
    except Exception as e:
        current_app.logger.exception(f"Failed to load triage history for client_id={client_id}: {e}")
        return jsonify({'error': 'Unable to load the triage history at this time.'}), 500
    finally:
        conn.close()


@triage_bp.route('/client/<int:client_id>')
@roles_required('counselor', 'admin')
def client_detail(client_id):
    # Counselors may open pending intake cases from the triage queue before accepting them.
    if not check_client_access(client_id, allow_unassigned_intake=True):
        return redirect(url_for('system_incident_module.counselor_dashboard'))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT c.*, u.user_full_name as client_name, u.user_email as client_email, u.user_phone_number,
                       IFNULL(u.user_account_status, 'Active') as account_status,
                       IFNULL(t.triage_status, 'Pending') as user_triage_status, t.triage_id, t.triage_notes,
                       t.counselor_id as triage_counselor_id,
                       IFNULL(t.triage_phase, 'Phase 1: Pre-Vital') as triage_phase,
                       IFNULL(t.triage_pre_vital_priority, c.client_risk_level) as triage_pre_vital_priority,
                       t.triage_post_vital_priority,
                       t.triage_vital_notes, t.triage_confirmed_type, t.triage_priority,
                       t.triage_reviewed_at, t.triage_validated_at
                FROM Client c
                JOIN User u ON c.user_id = u.user_id
                LEFT JOIN TriageRecord t ON c.client_id = t.client_id
                WHERE c.client_id = %s
                -- an open case first, as in the triage queue, then the latest one
                ORDER BY CASE WHEN t.triage_status IN ('Pending', 'Pending Validation', 'Accepted') THEN 1 ELSE 2 END,
                         t.triage_id DESC
                LIMIT 1
            """, (client_id,))
            client = cur.fetchone()
            is_counselor = (session.get('role') or '').lower() == 'counselor'
            left_this_counselor = bool(client) and is_counselor and client_left_counselor(cur, client_id, session.get('counselor_id'))
            # Has the case's counselor consulted the client since the case was assigned (or last changed)?
            consultation = (case_consultation(cur, {'triage_id': client['triage_id'], 'client_id': client_id,
                                                    'counselor_id': client['triage_counselor_id'],
                                                    'triage_reviewed_at': client['triage_reviewed_at']})
                            if client and client.get('triage_id') else {'consulted': False, 'how': None, 'since': None})
    finally:
        conn.close()

    if not client:
        return render_template('error.html', error_message="Client not found."), 404
    log_record_access(client_id)

    client_dict = dict(client)
    for field in ('triage_notes', 'triage_vital_notes', 'triage_confirmed_type', 'client_triage_notes',
                  'client_mental_health_history'):
        client_dict[field] = decrypt_text(client_dict.get(field))
    # Same rule as accept_client(): only an unowned case that is still pending can be accepted
    can_accept = (
        (session.get('role') or '').lower() == 'counselor'
        and client_dict.get('account_status') == 'Active'
        and client_dict.get('triage_id') is not None
        and client_dict.get('triage_counselor_id') is None
        and client_dict.get('user_triage_status') in ACCEPTABLE_TRIAGE_STATUSES
        and not left_this_counselor
    )
    # Deleting records needs the assigned counselor or an admin; a counselor reviewing an intake only reads it
    can_manage_records = check_assigned_counselor_access(client_id)
    # Phone and emergency contact are for the client's own counselor (or an admin), not for someone reading an intake
    phone, emergency_contact = (client_dict.pop(f, None) for f in ('user_phone_number', 'client_emergency_contact'))
    contacts = ({'phone': phone, 'dial': re.sub(r'[^0-9+]', '', phone or ''), 'emergency': emergency_contact}
                if can_manage_records else None)
    # The page offers only what the server would allow, so an unaccepted intake shows no actions that fail
    is_admin = (session.get('role') or '').lower() == 'admin'
    can_act = check_client_access(client_id)  # re-classify and the AI summary
    triage_open = (client_dict.get('triage_id') is not None
                   and client_dict.get('user_triage_status') not in CLOSED_TRIAGE_STATUSES)
    owns_case = is_admin or (client_dict.get('triage_counselor_id') is not None
                             and client_dict.get('triage_counselor_id') == session.get('counselor_id'))
    in_phase1 = 'Phase 1' in (client_dict.get('triage_phase') or 'Phase 1')
    # Phase 2 needs a consultation first (case_consultation); until then the button is shown disabled with the rule
    show_validate = triage_open and owns_case and in_phase1 and client_dict.get('triage_counselor_id') is not None
    can_validate = show_validate and consultation['consulted']
    # Re-classification changes a validated case; a case still in Phase 1 goes through Phase 2 first
    can_reclassify = can_act and not (triage_open and in_phase1)
    # Archiving closes the case (archive_triage_alert): its counselor or an admin, and a Severe case only after
    # Phase 2, so the button is shown disabled with that reason until then
    show_archive = triage_open and owns_case and client_dict.get('triage_counselor_id') is not None
    archive_blocked = (show_archive and client_dict.get('triage_priority') == 'Severe'
                       and client_dict.get('user_triage_status') != 'Validated')
    can_message = check_consultation_access(client_id)
    since = consultation.get('since')
    consultation_view = {
        'consulted': consultation['consulted'], 'how': consultation['how'], 'rule': CONSULTATION_RULE,
        'since': since.strftime('%Y-%m-%d %H:%M') if since and since.year > 1970 else '',
    }
    return render_template('client_detail.html', client=client_dict, can_accept=can_accept,
                           can_manage_records=can_manage_records, can_act=can_act,
                           show_validate=show_validate, can_validate=can_validate, can_reclassify=can_reclassify,
                           consultation=consultation_view, confirmable_types=CONFIRMABLE_TYPES,
                           show_archive=show_archive, archive_blocked=archive_blocked,
                           # The safety plan: read by whoever manages the record, written by the client's counselor only
                           can_write_plan=can_manage_records and not is_admin,
                           can_message=can_message, contacts=contacts, level_reference=LEVEL_REFERENCE)
