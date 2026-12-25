import logging
from flask import Blueprint, request, jsonify, session
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    risk_analyzer_model, log_record_access
)

logger = logging.getLogger('MindVision.AIProfiling')
ai_profiling_bp = Blueprint('ai_profiling_module', __name__)

CLINICAL_DISCLAIMER = (
    "MindVision AI profiling provides automated screening and clinical decision support. "
    "Type probabilities and questionnaire scores are not definitive psychiatric diagnoses and must be reviewed "
    "and confirmed by a licensed clinician."
)


@ai_profiling_bp.route('/api/analyze', methods=['POST'])
@roles_required('admin', 'counselor')
def analyze_text():
    # Counselors and admins only: clients never see AI probabilities or triage levels
    data = request.get_json(silent=True) or {}
    text = data.get('text', '')
    
    if not isinstance(text, str):
        return jsonify({'error': 'Journal content must be a text string.'}), 400
        
    cleaned_text = text.strip()
    if not cleaned_text:
        return jsonify({'error': 'Journal text cannot be empty.'}), 400
        
    if len(cleaned_text) > 10000:
        return jsonify({'error': 'Journal text exceeds the maximum permitted length of 10,000 characters.'}), 400
    
    try:
        analysis_result = risk_analyzer_model.analyze_journal(cleaned_text)
        return jsonify({
            'status': 'success', 
            'analysis': analysis_result,
            'clinical_disclaimer': CLINICAL_DISCLAIMER
        })
    except Exception as e:
        logger.exception(f"Error during AI risk analysis: {e}")
        return jsonify({'error': 'Failed to process AI risk analysis at this time.'}), 500


@ai_profiling_bp.route('/api/ai/recalculate_profile/<int:client_id>', methods=['POST'])
@roles_required('admin', 'counselor')
def recalculate_longitudinal_profile(client_id):
    if not check_client_access(client_id):
        return jsonify({'error': 'Unauthorized: Caseload access restricted.'}), 403
    log_record_access(client_id)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Questionnaire scores only (PHQ-9, GAD-7, DASS-21, each scaled 0-1): journals have no score since
            # 13 Dec 2026 (only type probabilities), and older journal risk indices are left out with them.
            cur.execute("""
                SELECT ap.risk_score, ap.risk_sentiment_result, ca.ca_submitted_at, ca.ca_type
                FROM ClinicalAssessment ca
                JOIN AIRiskProfile ap ON ca.ca_id = ap.ca_id
                WHERE ca.client_id = %s AND ca.ca_status = 'Completed'
                  AND ca.ca_type <> 'NLP_Journal' AND ap.risk_score IS NOT NULL
                ORDER BY ca.ca_submitted_at ASC, ca.ca_id ASC
            """, (client_id,))
            assessments = cur.fetchall()
            cur.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (client_id,))
            current = cur.fetchone()
            current_level = current['client_risk_level'] if current else None

            if not assessments:
                return jsonify({'status': 'error', 'message': 'No completed questionnaires (PHQ-9, GAD-7 or DASS-21) available for longitudinal computation.'}), 400

            # Group assessments by instrument type to preserve clinical integrity
            breakdown = {'PHQ-9': [], 'GAD-7': [], 'DASS-21': [], 'Other': []}
            all_scores = []
            
            for a in assessments:
                score = float(a['risk_score'])
                atype = a.get('ca_type') or 'Other'
                all_scores.append(score)
                if atype in breakdown:
                    breakdown[atype].append(score)
                else:
                    breakdown['Other'].append(score)
            
            # Exponential Weighted Moving Average (EWMA) over chronological entries
            alpha = 0.45
            weighted_score = all_scores[0]
            for s in all_scores[1:]:
                weighted_score = alpha * s + (1 - alpha) * weighted_score
            weighted_score = round(weighted_score, 2)
            
            # Trajectory per questionnaire: its first and latest score. Comparing a PHQ-9 with a later GAD-7
            # would read a change of questionnaire as a change in the client. Overall, any questionnaire that
            # rose counts first (safety first), then any that fell.
            trajectories = {}
            for name in ('PHQ-9', 'GAD-7', 'DASS-21'):
                scores = breakdown[name]
                if len(scores) >= 2:
                    delta = scores[-1] - scores[0]
                    trajectories[name] = ("Improving" if delta < -0.15
                                          else "Deteriorating" if delta > 0.15 else "Stable")
            if not trajectories:
                trajectory = "Baseline Active"
            elif "Deteriorating" in trajectories.values():
                trajectory = "Deteriorating"
            elif "Improving" in trajectories.values():
                trajectory = "Improving"
            else:
                trajectory = "Stable"
                
            if weighted_score >= 0.7:
                new_risk = "Severe"
            elif weighted_score >= 0.4:
                new_risk = "Moderate"
            elif weighted_score >= 0.2:
                new_risk = "Mild"
            else:
                new_risk = "Minimal"
            # A summary only: the client's level is never written here.
            # Automated results raise it when they are submitted, and only a
            # counselor lowers it (Phase 2 validation or re-classification).

        return jsonify({
            'status': 'success',
            'longitudinal_score': weighted_score,
            'longitudinal_risk_level': new_risk,
            'client_risk_level': current_level,
            'applied': False,
            'trajectory': trajectory,
            'trajectories': trajectories,
            'total_assessments_analyzed': len(all_scores),
            'instrument_breakdown': {
                k: len(v) for k, v in breakdown.items() if len(v) > 0
            },
            'clinical_disclaimer': CLINICAL_DISCLAIMER
        })
    except Exception as e:
        logger.exception(f"Error recalculating longitudinal profile for client_id={client_id}: {e}")
        return jsonify({'error': 'Failed to recalculate longitudinal risk profile.'}), 500
    finally:
        conn.close()
