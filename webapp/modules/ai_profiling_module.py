import logging
from flask import Blueprint, request, jsonify, session
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    risk_analyzer_model
)

logger = logging.getLogger('MindVision.AIProfiling')
ai_profiling_bp = Blueprint('ai_profiling_module', __name__)

CLINICAL_DISCLAIMER = (
    "MindVision AI risk profiling provides automated screening and clinical decision support. "
    "Algorithmic risk scores are not definitive psychiatric diagnoses and must be reviewed "
    "and confirmed by a licensed clinician."
)


@ai_profiling_bp.route('/api/analyze', methods=['POST'])
@roles_required('admin', 'counselor')
def analyze_text():
    # Counselors and admins only: clients never see AI tiers, probabilities or scores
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
        
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ap.risk_score, ap.risk_sentiment_result, ca.ca_submitted_at, ca.ca_type
                FROM ClinicalAssessment ca
                JOIN AIRiskProfile ap ON ca.ca_id = ap.ca_id
                WHERE ca.client_id = %s AND ca.ca_status = 'Completed'
                ORDER BY ca.ca_submitted_at ASC
            """, (client_id,))
            assessments = cur.fetchall()
            cur.execute("SELECT client_risk_level FROM Client WHERE client_id = %s", (client_id,))
            current = cur.fetchone()
            current_level = current['client_risk_level'] if current else None

            if not assessments:
                return jsonify({'status': 'error', 'message': 'No completed assessments available for longitudinal computation.'}), 400

            # Group assessments by instrument type to preserve clinical integrity
            breakdown = {'NLP_Journal': [], 'PHQ-9': [], 'GAD-7': [], 'DASS-21': [], 'Other': []}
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
            
            if len(all_scores) >= 2:
                delta = all_scores[-1] - all_scores[0]
                if delta < -0.15:
                    trajectory = "Improving"
                elif delta > 0.15:
                    trajectory = "Deteriorating"
                else:
                    trajectory = "Stable"
            else:
                trajectory = "Baseline Active"
                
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
