import json
import logging
from flask import Blueprint, request, jsonify, render_template, redirect, url_for, session
from datetime import datetime
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    risk_analyzer_model, encrypt_text, decrypt_text, resolve_assigned_counselor,
    symptom_band, questionnaire_message, journal_message, log_triage_event,
    dass21_scores, dass21_message, parse_subscales, DASS21_TIER, recent_questionnaire_rows
)

logger = logging.getLogger('MindVision.Assessment')
assessment_bp = Blueprint('assessment_module', __name__)

VALID_AGE_GROUPS = {
    "Prefer not to say", "18–24", "25–29", "30–39",
    "40–49", "50–59", "60–69", "70–79", "80 or older"
}

VALID_GENDERS = {"Prefer not to say", "Female", "Male", "Other"}

# Global Flourishing Study categories (match RiskAnalyzer's employment table and the web registration form).
# The last three are older values kept so previously stored answers stay valid.
VALID_EMPLOYMENT = {
    "Prefer not to say", "Employed by an employer", "Self-employed",
    "Retired", "Student", "Homemaker", "Unemployed and looking for a job", "None of these/other",
    "Unemployed", "Unable to work", "Other"
}

CLINICAL_DISCLAIMER = (
    "MindVision automated risk assessment is a clinical decision-support screening tool "
    "and does not constitute a definitive medical or psychiatric diagnosis. "
    "Evaluation by a licensed mental health clinician is required."
)


# Risk tiers in order of severity.
RISK_RANK = {'Minimal': 0, 'Mild': 1, 'Moderate': 2, 'Severe': 3}

# Shown to a client straight after a high-risk result (Malaysian services).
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


DRAFT_TYPES = {'NLP_Journal', 'PHQ-9', 'GAD-7'}


def _is_own_client_record(client_id):
    """Assessments are written by the client themselves, never on their behalf."""
    return (session.get('role') or '').lower() == 'client' and session.get('client_id') == client_id


def _clear_draft(cur, client_id, ca_type):
    """A submitted assessment replaces the client's saved draft of the same type."""
    cur.execute("DELETE FROM ClinicalAssessment WHERE client_id = %s AND ca_status = 'Draft' AND ca_type = %s",
                (client_id, ca_type))


def _higher_risk(a, b):
    """Return the more severe of two risk tiers."""
    return a if RISK_RANK.get(a, 0) >= RISK_RANK.get(b, 0) else b


def _raise_client_risk(cur, client_id, new_level):
    """
    Automated results (journal, PHQ-9, GAD-7) can only raise a client's risk level.
    Lowering it is a clinical decision, made by a counselor through Phase 2
    validation or reclassification. Returns the client's level after the update.
    """
    cur.execute("SELECT client_risk_level FROM Client WHERE client_id = %s FOR UPDATE", (client_id,))
    row = cur.fetchone() or {}
    current = row.get('client_risk_level') or 'Minimal'
    effective = _higher_risk(current, new_level)
    if effective != current:
        cur.execute("UPDATE Client SET client_risk_level = %s WHERE client_id = %s", (effective, client_id))
    return effective


def _previous_counselor(cur, client_id):
    """
    The last counselor who took this client's case (including archived cases), if their account
    is active. None when that relationship ended because the client changed counselor
    ('Transferred'): the client then goes to the shared intake queue instead.
    """
    cur.execute("""
        SELECT t.counselor_id, t.triage_status, IFNULL(u.user_account_status, 'Active') AS account_status
        FROM TriageRecord t
        JOIN Counselor c ON c.counselor_id = t.counselor_id
        JOIN User u ON u.user_id = c.user_id
        WHERE t.client_id = %s
        ORDER BY t.triage_id DESC
        LIMIT 1
    """, (client_id,))
    row = cur.fetchone()
    if not row or row['triage_status'] == 'Transferred' or row['account_status'] != 'Active':
        return None
    return row['counselor_id']


def _route_counselor(cur, client_id):
    """
    Who a new triage case goes to: the client's current counselor, else the last counselor
    who handled them (so a returning client goes back to their own counselor instead of the
    shared intake queue). None only for clients no active counselor has ever taken.
    """
    return resolve_assigned_counselor(cur, client_id) or _previous_counselor(cur, client_id)


def _register_phase1_triage(cur, client_id, level, risk_profile_id, note, alert_title, alert_msg):
    """
    Opens a Phase 1 triage case, or adds to the open one.
    An open case keeps its highest priority and all earlier notes, so a later,
    milder result can never hide an earlier crisis from the counselor.
    Returns the number of counselors notified.
    """
    cur.execute("""
        SELECT triage_id, counselor_id, triage_priority, triage_notes
        FROM TriageRecord
        WHERE client_id = %s AND triage_status IN ('Pending', 'Pending Validation')
        ORDER BY triage_id DESC LIMIT 1
        FOR UPDATE
    """, (client_id,))
    triage = cur.fetchone()

    if triage:
        existing = triage.get('triage_priority') or 'Minimal'
        priority = _higher_risk(existing, level)
        old_notes = decrypt_text(triage['triage_notes']) if triage.get('triage_notes') else ''
        stamp = datetime.now().strftime('%Y-%m-%d %H:%M')
        notes = f"{old_notes}\n[{stamp}] {note}" if old_notes else f"[{stamp}] {note}"
        # Keep the risk profile that set the current priority unless this result is at least as severe.
        profile_id = risk_profile_id if RISK_RANK.get(level, 0) >= RISK_RANK.get(existing, 0) else None
        # An open case nobody owns yet goes to the client's own (or previous) counselor when there is one
        active_counselor_id = triage.get('counselor_id') or _route_counselor(cur, client_id)
        cur.execute("""
            UPDATE TriageRecord
            SET risk_profile_id = COALESCE(%s, risk_profile_id),
                counselor_id = COALESCE(counselor_id, %s),
                triage_phase = 'Phase 1: Pre-Vital',
                triage_pre_vital_priority = %s,
                triage_priority = %s,
                triage_notes = %s,
                triage_status = 'Pending Validation',
                triage_reviewed_at = NOW()
            WHERE triage_id = %s
        """, (profile_id, active_counselor_id, priority, priority, encrypt_text(notes), triage['triage_id']))
        if RISK_RANK.get(priority, 0) > RISK_RANK.get(existing, 0):
            log_triage_event(cur, client_id, triage['triage_id'], 'Phase 1 priority raised',
                             from_level=existing, to_level=priority, notes=note)
    else:
        # Current counselor (same rule as chat and profile), else the counselor who last handled the
        # client; only clients no counselor has taken go to the shared intake queue.
        active_counselor_id = _route_counselor(cur, client_id)
        cur.execute("""
            INSERT INTO TriageRecord (
                client_id, counselor_id, risk_profile_id,
                triage_phase, triage_pre_vital_priority, triage_priority,
                triage_notes, triage_status, triage_reviewed_at
            ) VALUES (%s, %s, %s, 'Phase 1: Pre-Vital', %s, %s, %s, 'Pending Validation', NOW())
        """, (client_id, active_counselor_id, risk_profile_id, level, level, encrypt_text(note)))
        log_triage_event(cur, client_id, cur.lastrowid, 'Phase 1 opened', to_level=level,
                         notes=note + (' Routed to the client\'s counselor.' if active_counselor_id
                                       else ' Placed in the shared intake queue.'))

    return _dispatch_triage_alert(cur, client_id, active_counselor_id, alert_title, alert_msg)


def _dispatch_triage_alert(cur, client_id, counselor_id, title, message):
    """
    Dispatches triage notifications reliably.
    If a counselor is assigned, notifies that counselor directly.
    If unassigned (counselor_id is None), notifies all available counselors so unassigned intake is picked up.
    Returns the number of counselors notified.
    """
    notified = 0
    if counselor_id:
        cur.execute("SELECT user_id FROM Counselor WHERE counselor_id = %s", (counselor_id,))
        c_user = cur.fetchone()
        if c_user:
            cur.execute("""
                INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                VALUES (%s, %s, %s, 'Triage')
            """, (c_user['user_id'], title, message))
            notified = 1
    else:
        # Broadcast to all available counselors
        cur.execute("""
            SELECT u.user_id
            FROM Counselor c
            JOIN User u ON c.user_id = u.user_id
            WHERE c.counselor_availability_status = 'Available'
        """)
        for couns in cur.fetchall():
            cur.execute("""
                INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                VALUES (%s, %s, %s, 'Triage')
            """, (couns['user_id'], title, message))
            notified += 1
    return notified


# ==========================================
# 2. CLINICAL ASSESSMENT & AI PROFILING MODULE
# ==========================================

@assessment_bp.route('/api/assessments/<int:client_id>', methods=['POST'])
@login_required
def submit_assessment(client_id):
    if not _is_own_client_record(client_id):
        return jsonify({'error': 'Unauthorized: Cannot submit assessment for another client.'}), 403
        
    data = request.get_json(silent=True) or {}
    journal_text = (data.get('journal') or '').strip()
    if not journal_text:
        return jsonify({'error': 'Journal content is required.'}), 400
        
    if len(journal_text) > 10000:
        return jsonify({'error': 'Journal entry exceeds maximum length of 10,000 characters.'}), 400
    
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Retrieve Client Demographic Context from database profile (source of truth)
            cur.execute("""
                SELECT client_age_group, client_gender, client_employment_status, client_demographics_completed
                FROM Client WHERE client_id = %s
            """, (client_id,))
            client_demo_row = cur.fetchone() or {}
            
            # Demographic Context
            demographic_context = {
                "age_group": client_demo_row.get("client_age_group") or "Prefer not to say",
                "gender": client_demo_row.get("client_gender") or "Prefer not to say",
                "employment_status": client_demo_row.get("client_employment_status") or "Prefer not to say"
            }
            
            # Profile the journal: type probabilities from the model, severity per type from each
            # type's standard, plus the official bands of recent PHQ-9 / GAD-7 / DASS-21 results
            analysis_result = risk_analyzer_model.analyze_journal(
                journal_text, demographic_context=demographic_context,
                questionnaires=recent_questionnaire_rows(cur, client_id))
            calculated_risk_level = analysis_result['level']
            risk_score_val = analysis_result['score']
            profile = analysis_result['profile']

            demo_ctx = analysis_result.get('demographic_context', {})
            demo_applied = 1 if demo_ctx.get('applied') else 0
            demo_notes = demo_ctx.get('notes', '')

            # Save Assessment (AES-256-GCM Encrypted at Field Level)
            encrypted_journal = encrypt_text(journal_text)
            cur.execute("""
                INSERT INTO ClinicalAssessment (client_id, ca_type, ca_journal, ca_status)
                VALUES (%s, 'NLP_Journal', %s, 'Completed')
            """, (client_id, encrypted_journal))
            ca_id = cur.lastrowid
            _clear_draft(cur, client_id, 'NLP_Journal')

            # Save into AIRiskProfile; the profile quotes the journal, so it is encrypted like the journal
            cur.execute("""
                INSERT INTO AIRiskProfile (client_id, ca_id, risk_sentiment_result, risk_score,
                                           demographic_context_applied, demographic_factor_notes,
                                           risk_primary_condition, risk_profile_detail, risk_model_version)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (client_id, ca_id, calculated_risk_level, risk_score_val, demo_applied, demo_notes,
                  analysis_result.get('primary_type'), encrypt_text(json.dumps(profile)),
                  analysis_result.get('model_version')))
            risk_profile_id = cur.lastrowid

            # Update Client Risk (automated results can only raise it)
            overall_level = _raise_client_risk(cur, client_id, calculated_risk_level)

            # Two-Phase Triage: Automatically register Phase 1 (Pre-Vital Assessment) for clinical review
            counselors_notified = 0
            crisis_terms = analysis_result.get('crisis_terms') or []
            if calculated_risk_level in ['Moderate', 'Severe']:
                crisis_note = (
                    f"CRITICAL: crisis language detected ({', '.join(crisis_terms)}); escalated to Severe for urgent review. "
                    if crisis_terms else ''
                )
                deciding = next((p for p in profile['profiles'] if p['type'] == profile['overall']['deciding_type']), None)
                finding = (f"{deciding['type']} {deciding['tier']} ({deciding['standard_level']})"
                           if deciding else calculated_risk_level)
                likely = ', '.join(f"{t['type']} {t['probability']:.0%}" for t in profile['types'][:3]) if profile['types'] else ''
                phase1_note = (f"Phase 1 automated journal profile: {calculated_risk_level}, set by {finding}. "
                               + (f"Most likely types: {likely}. " if likely else '')
                               + f"{crisis_note}Awaiting Phase 2 clinical vital evaluation. {demo_notes}")
                # Notifications are stored unencrypted, so they carry the level only; the mental health
                # type and reasons stay in the encrypted triage note and journal profile.
                alert_title = (
                    "Critical Triage Alert: Crisis Language Detected" if crisis_terms
                    else f"Urgent Triage Request ({calculated_risk_level} Risk)"
                )
                alert_msg = (f"Patient submitted a {calculated_risk_level} risk journal. Open the client record "
                             f"for the type profile and reasons. Requires Phase 2 vital assessment.")
                counselors_notified = _register_phase1_triage(
                    cur, client_id, calculated_risk_level, risk_profile_id, phase1_note, alert_title, alert_msg)
            has_counselor = bool(resolve_assigned_counselor(cur, client_id))

        conn.commit()
        show_crisis = calculated_risk_level == 'Severe' or bool(crisis_terms)
        # The AI level and score are stored for the counselor's Phase 2 review; the client
        # gets a plain message, plus crisis contacts when needed.
        return jsonify({
            'status': 'success',
            'client_message': journal_message(counselors_notified > 0, has_counselor),
            'counselor_notified': counselors_notified > 0,
            'crisis_support': CRISIS_SUPPORT if show_crisis else None,
            'clinical_disclaimer': CLINICAL_DISCLAIMER
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error submitting assessment for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to process clinical assessment at this time.'}), 500
    finally:
        conn.close()


@assessment_bp.route('/api/client/demographics', methods=['GET', 'POST'])
@assessment_bp.route('/api/client/<int:client_id>/demographics', methods=['GET', 'POST'])
@login_required
def manage_client_demographics(client_id=None):
    current_role = (session.get('role') or session.get('user_role') or '').lower()
    target_client_id = client_id or session.get('client_id')
    
    if not target_client_id:
        return jsonify({'status': 'error', 'message': 'Client profile ID not found.'}), 400
        
    # Enforce strict object-level authorization on both GET and POST
    if not check_client_access(target_client_id):
        return jsonify({'status': 'error', 'message': 'Unauthorized access to client demographics.'}), 403

    # Only client self-editing and administrators may modify demographic information
    if request.method == 'POST' and current_role not in ['client', 'admin']:
        return jsonify({'status': 'error', 'message': 'Only clients and administrators may update demographic profiles.'}), 403

    conn = get_db()
    try:
        with conn.cursor() as cur:
            if request.method == 'GET':
                cur.execute("""
                    SELECT client_id, client_age_group, client_gender, client_employment_status, client_demographics_completed
                    FROM Client WHERE client_id = %s
                """, (target_client_id,))
                row = cur.fetchone() or {}
                
                return jsonify({
                    'status': 'success',
                    'demographics': {
                        'client_id': target_client_id,
                        'age_group': row.get('client_age_group') or 'Prefer not to say',
                        'gender': row.get('client_gender') or 'Prefer not to say',
                        'employment_status': row.get('client_employment_status') or 'Prefer not to say',
                        'completed': bool(row.get('client_demographics_completed'))
                    },
                    'options': {
                        'age_groups': sorted(list(VALID_AGE_GROUPS)),
                        'genders': sorted(list(VALID_GENDERS)),
                        'employment_statuses': sorted(list(VALID_EMPLOYMENT))
                    }
                })
            elif request.method == 'POST':
                data = request.get_json(silent=True) or {}
                age_group = data.get('age_group', 'Prefer not to say')
                gender = data.get('gender', 'Prefer not to say')
                employment_status = data.get('employment_status', 'Prefer not to say')
                
                # Validate inputs against defined permissible medical option sets
                if age_group not in VALID_AGE_GROUPS:
                    return jsonify({'status': 'error', 'message': 'Invalid age group option.'}), 400
                if gender not in VALID_GENDERS:
                    return jsonify({'status': 'error', 'message': 'Invalid gender option.'}), 400
                if employment_status not in VALID_EMPLOYMENT:
                    return jsonify({'status': 'error', 'message': 'Invalid employment status option.'}), 400
                    
                completed = 1 if (age_group != 'Prefer not to say' or gender != 'Prefer not to say' or employment_status != 'Prefer not to say') else 0
                # 'responded' marks that the client went through the questions, even if they
                # chose "Prefer not to say" for all three, so they aren't asked again.
                if data.get('responded') is True:
                    completed = 1

                cur.execute("""
                    UPDATE Client
                    SET client_age_group = %s, client_gender = %s, client_employment_status = %s, client_demographics_completed = %s
                    WHERE client_id = %s
                """, (age_group, gender, employment_status, completed, target_client_id))
                
        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'Demographics saved successfully.',
            'demographics': {
                'client_id': target_client_id,
                'age_group': age_group,
                'gender': gender,
                'employment_status': employment_status,
                'completed': bool(completed)
            }
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error managing demographics for client_id={target_client_id}: {e}")
        return jsonify({'status': 'error', 'message': 'Failed to process demographic data.'}), 500
    finally:
        conn.close()


@assessment_bp.route('/api/assessments/phq9/<int:client_id>', methods=['POST'])
@login_required
def submit_phq9(client_id):
    if not _is_own_client_record(client_id):
        return jsonify({'error': 'Unauthorized: Cannot submit assessment for another client.'}), 403
        
    data = request.get_json(silent=True) or {}
    answers = data.get('answers', []) # List of 9 ints (0-3)
    if not isinstance(answers, list) or len(answers) != 9:
        return jsonify({'error': 'PHQ-9 requires exactly 9 integer responses.'}), 400
        
    try:
        int_answers = [int(a) for a in answers]
        if any(a < 0 or a > 3 for a in int_answers):
            raise ValueError()
    except Exception:
        return jsonify({'error': 'Each answer must be an integer between 0 and 3.'}), 400
        
    total_score = sum(int_answers)
    item_9_score = int_answers[8]
    has_suicidal_ideation = item_9_score > 0
    
    # Standard Clinical PHQ-9 Severity Cutoffs
    if total_score >= 20:
        base_risk_level = 'Severe'
    elif total_score >= 15:
        base_risk_level = 'Moderate'
    elif total_score >= 10:
        base_risk_level = 'Moderate'
    elif total_score >= 5:
        base_risk_level = 'Mild'
    else:
        base_risk_level = 'Minimal'
        
    # Clinical Safety Escalation: Positive response to Item 9 mandates clinical triage
    risk_level = 'Severe' if (has_suicidal_ideation and base_risk_level in ['Minimal', 'Mild', 'Moderate']) else base_risk_level
    normalized_score = round(min(1.0, total_score / 27.0), 3)
    
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO ClinicalAssessment (client_id, ca_type, ca_total_score, ca_status)
                VALUES (%s, 'PHQ-9', %s, 'Completed')
            """, (client_id, total_score))
            ca_id = cur.lastrowid
            _clear_draft(cur, client_id, 'PHQ-9')
            
            cur.execute("""
                INSERT INTO AIRiskProfile (client_id, ca_id, risk_sentiment_result, risk_score)
                VALUES (%s, %s, %s, %s)
            """, (client_id, ca_id, risk_level, normalized_score))
            risk_profile_id = cur.lastrowid
            
            overall_level = _raise_client_risk(cur, client_id, risk_level)

            # Two-Phase Triage Registration
            counselors_notified = 0
            if risk_level in ['Moderate', 'Severe'] or has_suicidal_ideation:
                raw_triage_note = (
                    f"Phase 1 PHQ-9 intake score {total_score}/27. CRITICAL: Suicidal ideation flagged on Item 9: {item_9_score}/3. Requires urgent clinical vital evaluation."
                    if has_suicidal_ideation else
                    f"Phase 1 PHQ-9 intake score {total_score}/27. Awaiting Phase 2 clinical vital evaluation."
                )
                # Clinical Safety Alert: Always dispatched for suicidal ideation or
                # severe scores. Notifications are stored unencrypted, so they give
                # the level and score only; the item 9 detail stays in the
                # encrypted triage note above.
                if has_suicidal_ideation:
                    alert_title = f'Critical Triage Alert ({risk_level} PHQ-9 Result)'
                    alert_msg = (f'Patient submitted a PHQ-9 with a {risk_level} result (score {total_score}/27, '
                                 f'raised by a safety item). Open the client record for details. Requires clinical evaluation.')
                else:
                    alert_title = 'Urgent Triage Alert (Phase 1: Pre-Vital)'
                    alert_msg = f'Patient submitted a PHQ-9 with a {risk_level} result (score {total_score}/27). Requires clinical evaluation.'
                counselors_notified = _register_phase1_triage(
                    cur, client_id, risk_level, risk_profile_id, raw_triage_note, alert_title, alert_msg)

        conn.commit()
        show_crisis = risk_level == 'Severe' or has_suicidal_ideation
        return jsonify({
            'status': 'success',
            'type': 'PHQ-9',
            'total_score': total_score,
            'max_score': 27,
            'symptom_level': symptom_band('PHQ-9', total_score)['band'],
            'client_message': questionnaire_message('PHQ-9', total_score, counselors_notified > 0),
            'item_9_score': item_9_score,
            'suicidal_ideation_flag': has_suicidal_ideation,
            'risk_level': risk_level,
            'risk_score': normalized_score,
            'overall_risk_level': overall_level,
            'counselor_notified': counselors_notified > 0,
            'crisis_support': CRISIS_SUPPORT if show_crisis else None,
            'clinical_disclaimer': CLINICAL_DISCLAIMER
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error submitting PHQ-9 for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to process PHQ-9 assessment.'}), 500
    finally:
        conn.close()


@assessment_bp.route('/api/assessments/gad7/<int:client_id>', methods=['POST'])
@login_required
def submit_gad7(client_id):
    if not _is_own_client_record(client_id):
        return jsonify({'error': 'Unauthorized: Cannot submit assessment for another client.'}), 403
        
    data = request.get_json(silent=True) or {}
    answers = data.get('answers', []) # List of 7 ints (0-3)
    if not isinstance(answers, list) or len(answers) != 7:
        return jsonify({'error': 'GAD-7 requires exactly 7 integer responses.'}), 400
        
    try:
        int_answers = [int(a) for a in answers]
        if any(a < 0 or a > 3 for a in int_answers):
            raise ValueError()
    except Exception:
        return jsonify({'error': 'Each answer must be an integer between 0 and 3.'}), 400
        
    total_score = sum(int_answers)
    if total_score >= 15:
        risk_level = 'Severe'
    elif total_score >= 10:
        risk_level = 'Moderate'
    elif total_score >= 5:
        risk_level = 'Mild'
    else:
        risk_level = 'Minimal'
        
    normalized_score = round(min(1.0, total_score / 21.0), 3)
    
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO ClinicalAssessment (client_id, ca_type, ca_total_score, ca_status)
                VALUES (%s, 'GAD-7', %s, 'Completed')
            """, (client_id, total_score))
            ca_id = cur.lastrowid
            _clear_draft(cur, client_id, 'GAD-7')
            
            cur.execute("""
                INSERT INTO AIRiskProfile (client_id, ca_id, risk_sentiment_result, risk_score)
                VALUES (%s, %s, %s, %s)
            """, (client_id, ca_id, risk_level, normalized_score))
            risk_profile_id = cur.lastrowid
            
            overall_level = _raise_client_risk(cur, client_id, risk_level)

            # Two-Phase Triage Registration
            counselors_notified = 0
            if risk_level in ['Moderate', 'Severe']:
                raw_triage_note = f'Phase 1 GAD-7 anxiety intake score {total_score}/21 ({risk_level} risk). Awaiting Phase 2 clinical vital evaluation.'
                alert_title = f'Urgent Triage Alert ({risk_level} Anxiety Risk)'
                alert_msg = f'Patient submitted GAD-7 with {risk_level} score ({total_score}/21). Requires Phase 2 vital assessment.'
                counselors_notified = _register_phase1_triage(
                    cur, client_id, risk_level, risk_profile_id, raw_triage_note, alert_title, alert_msg)

        conn.commit()
        return jsonify({
            'status': 'success',
            'type': 'GAD-7',
            'total_score': total_score,
            'max_score': 21,
            'symptom_level': symptom_band('GAD-7', total_score)['band'],
            'client_message': questionnaire_message('GAD-7', total_score, counselors_notified > 0),
            'risk_level': risk_level,
            'risk_score': normalized_score,
            'overall_risk_level': overall_level,
            'counselor_notified': counselors_notified > 0,
            'crisis_support': CRISIS_SUPPORT if risk_level == 'Severe' else None,
            'clinical_disclaimer': CLINICAL_DISCLAIMER
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error submitting GAD-7 for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to process GAD-7 assessment.'}), 500
    finally:
        conn.close()


@assessment_bp.route('/api/assessments/dass21/<int:client_id>', methods=['POST'])
@login_required
def submit_dass21(client_id):
    """
    DASS-21 (Lovibond & Lovibond, 1995; public domain). 21 items rated 0-3 for the past week.
    Each subscale (depression, anxiety, stress) is the sum of its 7 items doubled (0-42) and banded
    with the official cut-offs; the risk tier is the most severe subscale tier.
    """
    if not _is_own_client_record(client_id):
        return jsonify({'error': 'Unauthorized: Cannot submit assessment for another client.'}), 403

    data = request.get_json(silent=True) or {}
    answers = data.get('answers', [])
    if not isinstance(answers, list) or len(answers) != 21:
        return jsonify({'error': 'DASS-21 requires exactly 21 integer responses.'}), 400
    try:
        int_answers = [int(a) for a in answers]
        if any(isinstance(a, bool) or a < 0 or a > 3 for a in answers) or any(a < 0 or a > 3 for a in int_answers):
            raise ValueError()
    except Exception:
        return jsonify({'error': 'Each answer must be an integer between 0 and 3.'}), 400

    subscales = dass21_scores(int_answers)
    bands = {name: symptom_band(f'DASS-21 {name}', score)['band'] for name, score in subscales.items()}
    risk_level = 'Minimal'
    for band in bands.values():
        risk_level = _higher_risk(risk_level, DASS21_TIER[band])
    total_score = sum(subscales.values())
    normalized_score = round(min(1.0, max(subscales.values()) / 42.0), 3)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO ClinicalAssessment (client_id, ca_type, ca_total_score, ca_subscale_scores, ca_status)
                VALUES (%s, 'DASS-21', %s, %s, 'Completed')
            """, (client_id, total_score, json.dumps(subscales)))
            ca_id = cur.lastrowid

            cur.execute("""
                INSERT INTO AIRiskProfile (client_id, ca_id, risk_sentiment_result, risk_score)
                VALUES (%s, %s, %s, %s)
            """, (client_id, ca_id, risk_level, normalized_score))
            risk_profile_id = cur.lastrowid

            _raise_client_risk(cur, client_id, risk_level)

            counselors_notified = 0
            if risk_level in ['Moderate', 'Severe']:
                summary = ', '.join(f'{name} {score}/42 ({bands[name]})' for name, score in subscales.items())
                raw_triage_note = f'Phase 1 DASS-21 intake: {summary}. Awaiting Phase 2 clinical vital evaluation.'
                alert_title = f'Urgent Triage Alert ({risk_level} DASS-21 Result)'
                alert_msg = f'Patient submitted a DASS-21 with a {risk_level} result. Requires Phase 2 vital assessment.'
                counselors_notified = _register_phase1_triage(
                    cur, client_id, risk_level, risk_profile_id, raw_triage_note, alert_title, alert_msg)

        conn.commit()
        return jsonify({
            'status': 'success',
            'type': 'DASS-21',
            'subscales': subscales,
            'max_score': 42,
            'symptom_levels': bands,
            'client_message': dass21_message(subscales, counselors_notified > 0),
            # No triage tier or risk index: clients see the official bands only
            'counselor_notified': counselors_notified > 0,
            'crisis_support': CRISIS_SUPPORT if risk_level == 'Severe' else None,
            'clinical_disclaimer': CLINICAL_DISCLAIMER
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error submitting DASS-21 for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to process DASS-21 assessment.'}), 500
    finally:
        conn.close()


@assessment_bp.route('/api/assessments/draft/<int:client_id>', methods=['GET', 'POST'])
@login_required
def assessment_draft(client_id):
    # Drafts are private to the client until submitted
    if not _is_own_client_record(client_id):
        return jsonify({'error': 'Unauthorized'}), 403
        
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if request.method == 'GET':
                cur.execute("""
                    SELECT * FROM ClinicalAssessment 
                    WHERE client_id = %s AND ca_status = 'Draft' 
                    ORDER BY ca_submitted_at DESC LIMIT 1
                """, (client_id,))
                draft = cur.fetchone()
                draft_dict = dict(draft) if draft else None
                if draft_dict and draft_dict.get('ca_journal'):
                    draft_dict['ca_journal'] = decrypt_text(draft_dict['ca_journal'])
                return jsonify({'status': 'success', 'draft': draft_dict})
                
            elif request.method == 'POST':
                data = request.get_json(silent=True) or {}
                journal = (data.get('journal') or '').strip()
                ca_type = data.get('type') or 'NLP_Journal'
                if ca_type not in DRAFT_TYPES:
                    return jsonify({'error': 'Invalid draft type.'}), 400
                if len(journal) > 10000:
                    return jsonify({'error': 'Draft exceeds maximum length of 10,000 characters.'}), 400
                encrypted_draft = encrypt_text(journal) if journal else ''
                
                cur.execute("""
                    SELECT ca_id FROM ClinicalAssessment 
                    WHERE client_id = %s AND ca_status = 'Draft' AND ca_type = %s
                """, (client_id, ca_type))
                existing = cur.fetchone()
                if existing:
                    cur.execute("""
                        UPDATE ClinicalAssessment 
                        SET ca_journal = %s, ca_submitted_at = NOW() 
                        WHERE ca_id = %s
                    """, (encrypted_draft, existing['ca_id']))
                else:
                    cur.execute("""
                        INSERT INTO ClinicalAssessment (client_id, ca_type, ca_journal, ca_status) 
                        VALUES (%s, %s, %s, 'Draft')
                    """, (client_id, ca_type, encrypted_draft))
                conn.commit()
                return jsonify({'status': 'success', 'message': 'Draft saved successfully.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error handling draft for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to process draft.'}), 500
    finally:
        conn.close()


@assessment_bp.route('/api/assessments/<int:ca_id>/delete', methods=['POST', 'DELETE'])
@roles_required('admin', 'counselor')
def delete_assessment(ca_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT client_id FROM ClinicalAssessment WHERE ca_id = %s", (ca_id,))
            ca_row = cur.fetchone()
            if not ca_row:
                return jsonify({'error': 'Assessment record not found.'}), 404
                
            # Counselors may only purge assessments for clients in their assigned caseload
            if session.get('role') == 'counselor':
                if not check_client_access(ca_row['client_id']):
                    return jsonify({'error': 'Unauthorized: Cannot purge assessments outside your assigned caseload.'}), 403
                    
            # Triage records stay as clinical history; only their link to the deleted AI result is cleared
            cur.execute("""
                UPDATE TriageRecord SET risk_profile_id = NULL
                WHERE risk_profile_id IN (SELECT risk_profile_id FROM AIRiskProfile WHERE ca_id = %s)
            """, (ca_id,))
            cur.execute("DELETE FROM AIRiskProfile WHERE ca_id = %s", (ca_id,))
            cur.execute("DELETE FROM ClinicalAssessment WHERE ca_id = %s", (ca_id,))
        conn.commit()
        return jsonify({'status': 'success', 'message': 'Assessment purged.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error deleting assessment ca_id={ca_id}: {e}")
        return jsonify({'error': 'Failed to purge assessment record.'}), 500
    finally:
        conn.close()


@assessment_bp.route('/api/journals/<int:client_id>', methods=['GET'])
@roles_required('counselor', 'admin')
def get_client_journals(client_id):
    # Read-only history: counselors may review an unassigned intake before deciding to accept it
    # (same rule as the client record page). Deleting still needs the assigned counselor or an admin.
    if not check_client_access(client_id, allow_unassigned_intake=True):
        return jsonify({'error': 'Unauthorized: Caseload access restricted.'}), 403
    
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Each completed assessment with its AI result (risk index and tier) for the counselor's review;
            # journals also carry their type profile (probabilities, severity per type, reasons, evidence)
            cur.execute("""
                SELECT ca.*, ap.risk_score, ap.risk_sentiment_result, ap.demographic_context_applied,
                       ap.risk_primary_condition, ap.risk_profile_detail, ap.risk_model_version
                FROM ClinicalAssessment ca
                LEFT JOIN AIRiskProfile ap ON ap.ca_id = ca.ca_id
                WHERE ca.client_id = %s AND ca.ca_status = 'Completed'
                ORDER BY ca.ca_submitted_at DESC, ca.ca_id DESC
            """, (client_id,))
            journals = []
            for row in cur.fetchall():
                j_dict = dict(row)
                j_dict['ca_journal'] = decrypt_text(j_dict.get('ca_journal'))
                detail = j_dict.pop('risk_profile_detail', None)
                j_dict['risk_profile'] = None
                if detail:
                    try:
                        j_dict['risk_profile'] = json.loads(decrypt_text(detail))
                    except (ValueError, TypeError):
                        logger.warning(f"Unreadable risk profile for ca_id={j_dict.get('ca_id')}")
                if j_dict.get('ca_type') == 'DASS-21':
                    j_dict['ca_subscale_scores'] = parse_subscales(j_dict.get('ca_subscale_scores'))
                journals.append(j_dict)
        return jsonify({'journals': journals})
    except Exception as e:
        logger.exception(f"Error fetching journals for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to retrieve client journals.'}), 500
    finally:
        conn.close()
