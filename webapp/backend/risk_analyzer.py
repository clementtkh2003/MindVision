"""
MindVision AI Profiling Engine (v2).

1. The profiling model (one DistilBERT encoder, two outputs) reads the journal in overlapping
   windows of the length it was trained with (256 tokens for the deployed model) and gives
     - the probability of each of 13 types (Normal + 12 mental health types), averaged over windows
     - a text severity (Minimal..Severe) learned from expert-annotated depression posts,
       taken from the window with the highest expected severity
2. The standards engine (clinical_standards.py) finds the symptoms the journal describes and grades
   each likely type with its own published standard, adding the official bands of recent
   PHQ-9 / GAD-7 / DASS-21 results. The highest graded risk type sets the triage tier.
3. Explicit crisis language always escalates to Severe.
4. Global Flourishing Study demographics adjust the 0-1 risk index only; the tier comes from
   the standards, so demographics never change it.
"""
import json
import os
import re
import sys

import numpy as np
import tensorflow as tf
from transformers import AutoTokenizer, TFDistilBertModel

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clinical_standards import MODEL_TYPES, build_profile  # noqa: E402
from text_cleaning import clean_text, straighten_quotes  # noqa: E402

MODEL_DIR_NAME = "mindvision_profiler_v2"
# Window length in tokens: the model's own --max-len, read from its labels.json (128 for the deployed
# model). MAX_SEQ_LENGTH is used only for a model whose labels.json does not give it.
MAX_SEQ_LENGTH = 128
# Consecutive windows share this many tokens.
_WINDOW_OVERLAP = 32
# 10,000 characters is roughly 2,500 tokens, so 40 windows covers the longest allowed journal.
_MAX_CHUNKS = 40

# Risk index (0-1) shown to counselors: the floor of the tier plus up to 0.2 for how strongly the
# deciding type is expressed. Crisis language lifts it to at least 0.9.
_TIER_FLOOR = {"Minimal": 0.0, "Mild": 0.25, "Moderate": 0.5, "Severe": 0.75}

# Crisis language that must always reach a clinician, whatever the model predicts.
# Word boundaries avoid false matches such as "diet", "studied" or "skills".
_CRISIS_PATTERNS = [
    r"\bsuicid(?:e|al|ality)\b",
    r"\bkill(?:ing)?\s+my\s*self\b",
    r"\bend(?:ing)?\s+(?:my|this)\s+life\b",
    r"\bend\s+it\s+all\b",
    r"\btake\s+my\s+(?:own\s+)?life\b",
    r"\b(?:want|wanna|going|plan(?:ning)?)\s+(?:to\s+)?die\b",
    r"\bbetter\s+off\s+dead\b",
    r"\bno\s+reason\s+to\s+live\b",
    r"\b(?:don'?t|do\s+not)\s+want\s+to\s+(?:live|be\s+alive|wake\s+up)\b",
    r"\bself[\s-]?harm(?:ing)?\b",
    r"\b(?:hurt|cut|cutting|harm(?:ing)?)\s+my\s*self\b",
    r"\boverdos(?:e|ing)\b",
]
_CRISIS_RE = re.compile("|".join(_CRISIS_PATTERNS), re.IGNORECASE)


def detect_crisis_language(text: str) -> list:
    """Returns the distinct crisis phrases found in the text (empty list if none)."""
    if not text:
        return []
    found = []
    for match in _CRISIS_RE.finditer(straighten_quotes(text)):
        phrase = match.group(0).lower()
        if phrase not in found:
            found.append(phrase)
    return found


class RiskAnalyzer:
    # Source: Bradshaw et al., "Demographic variation in symptoms of depression and anxiety across
    # 22 Global Flourishing Study countries", Communications Medicine (accepted Dec 2025),
    # doi:10.1038/s43856-025-01366-9. N = 202,898 adults, 22 countries.
    #
    # From the paper: the "depression" and "anxiety" proportions per group (meta-analysed tables)
    # and the full-sample baselines (depression 0.33, anxiety 0.30).
    # Project design choices (NOT from the paper):
    #   - "composite" = mean of depression and anxiety; baseline composite = 0.315
    #   - "delta" = composite - 0.315
    #   - gender "Other" delta is held at 0.000 on purpose: that estimate rests on very few
    #     respondents (confidence interval 0.04-0.60 for depression), too uncertain to lower risk on
    #   - factor weights (age 40%, employment 40%, gender 20%), the 0.5 calibration factor and
    #     the +/-0.10 cap in evaluate_demographic_context()
    DEMOGRAPHIC_BENCHMARKS = {
        "baseline_composite": 0.315,
        "age": {
            "18–24": {"depression": 0.40, "anxiety": 0.38, "composite": 0.390, "delta": 0.075},
            "25–29": {"depression": 0.35, "anxiety": 0.34, "composite": 0.345, "delta": 0.030},
            "30–39": {"depression": 0.33, "anxiety": 0.32, "composite": 0.325, "delta": 0.010},
            "40–49": {"depression": 0.30, "anxiety": 0.29, "composite": 0.295, "delta": -0.020},
            "50–59": {"depression": 0.28, "anxiety": 0.26, "composite": 0.270, "delta": -0.045},
            "60–69": {"depression": 0.25, "anxiety": 0.22, "composite": 0.235, "delta": -0.080},
            "70–79": {"depression": 0.23, "anxiety": 0.20, "composite": 0.215, "delta": -0.100},
            "80 or older": {"depression": 0.16, "anxiety": 0.09, "composite": 0.125, "delta": -0.190},
        },
        "gender": {
            "Female": {"depression": 0.32, "anxiety": 0.31, "composite": 0.315, "delta": 0.000},
            "Male": {"depression": 0.29, "anxiety": 0.26, "composite": 0.275, "delta": -0.040},
            # Formula would give -0.150; held at 0.000 because the estimate is too uncertain (see note above)
            "Other": {"depression": 0.20, "anxiety": 0.13, "composite": 0.165, "delta": 0.000},
        },
        "employment": {
            "Unemployed and looking for a job": {"depression": 0.42, "anxiety": 0.39, "composite": 0.405, "delta": 0.090},
            "Student": {"depression": 0.37, "anxiety": 0.35, "composite": 0.360, "delta": 0.045},
            "None of these/other": {"depression": 0.37, "anxiety": 0.34, "composite": 0.355, "delta": 0.040},
            "Homemaker": {"depression": 0.33, "anxiety": 0.31, "composite": 0.320, "delta": 0.005},
            "Employed by an employer": {"depression": 0.30, "anxiety": 0.28, "composite": 0.290, "delta": -0.025},
            "Self-employed": {"depression": 0.29, "anxiety": 0.27, "composite": 0.280, "delta": -0.035},
            "Retired": {"depression": 0.24, "anxiety": 0.20, "composite": 0.220, "delta": -0.095},
        }
    }

    def __init__(self, model_dir=None):
        self.model_dir = model_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", MODEL_DIR_NAME)
        self.tokenizer = None
        self.model = None            # the DistilBERT encoder
        self.heads = None
        self.meta = {}
        self.max_len = MAX_SEQ_LENGTH
        self.type_labels = []
        self.severity_labels = []
        self._load_model()

    @property
    def model_version(self):
        return self.meta.get("version", "2.0") if self.model is not None else "rules-only"

    def _load_model(self):
        heads_path = os.path.join(self.model_dir, "heads.npz")
        if not os.path.exists(heads_path):
            print(f"Warning: profiling model not found in {self.model_dir}. The standards engine runs on its own (no probabilities).")
            return
        try:
            print("Loading the MindVision profiling model...")
            with open(os.path.join(self.model_dir, "labels.json"), encoding="utf-8") as f:
                self.meta = json.load(f)
            self.max_len = int(self.meta.get("max_len") or MAX_SEQ_LENGTH)
            self.type_labels = self.meta.get("type_labels") or []
            self.severity_labels = self.meta.get("severity_labels") or []
            heads = np.load(heads_path)
            self.heads = {k: heads[k] for k in heads.files}
            self.tokenizer = AutoTokenizer.from_pretrained(self.model_dir)
            self.model = TFDistilBertModel.from_pretrained(os.path.join(self.model_dir, "encoder"))
            if not self.type_labels:  # labels.json written mid-training has no label lists yet
                from profiling_data import SEVERITY_LABELS, TYPE_LABELS
                self.type_labels, self.severity_labels = TYPE_LABELS, SEVERITY_LABELS
            self._predict("Warmup health probe")
            print("Profiling model loaded and pre-warmed.")
        except Exception as e:
            print(f"Error loading profiling model: {e}")
            self.model = self.tokenizer = self.heads = None

    def evaluate_demographic_context(self, context: dict) -> dict:
        """
        Evaluates supporting demographic context (Age group, Gender, Employment status)
        grounded in the 22-Country Global Flourishing Study (Communications Medicine 2026).
        
        If client chooses all 'Prefer not to say' (or context is unprovided), context is skipped.
        """
        if not context or not isinstance(context, dict):
            return {
                "applied": False,
                "skipped": True,
                "reason": "No demographic context provided",
                "delta": 0.0,
                "notes": "Demographic context skipped (not provided)."
            }

        age_val = (context.get("age_group") or context.get("client_age_group") or "").strip()
        gender_val = (context.get("gender") or context.get("client_gender") or "").strip()
        emp_val = (context.get("employment_status") or context.get("client_employment_status") or "").strip()

        # Check if all fields are 'Prefer not to say', empty, or 'Not Specified'
        def is_skip(val):
            return not val or val.lower() in ["prefer not to say", "not specified", "none", "unknown"]

        if is_skip(age_val) and is_skip(gender_val) and is_skip(emp_val):
            return {
                "applied": False,
                "skipped": True,
                "reason": "All fields selected as 'Prefer not to say'",
                "delta": 0.0,
                "notes": "Client selected 'Prefer not to say' for all demographic attributes. Demographic context skipped."
            }

        # Weighting for active factors: age (40%), employment (40%), gender (20%)
        active_weights = 0.0
        weighted_delta = 0.0
        explanations = []

        # Age group factor
        if not is_skip(age_val):
            # Match standard hyphen or en-dash
            norm_age = age_val.replace("-", "–")
            age_data = self.DEMOGRAPHIC_BENCHMARKS["age"].get(norm_age)
            if not age_data:
                # Fallback matching
                for k, v in self.DEMOGRAPHIC_BENCHMARKS["age"].items():
                    if k.replace("–", "-") == age_val.replace("–", "-"):
                        age_data = v
                        norm_age = k
                        break
            if age_data:
                w = 0.40
                active_weights += w
                weighted_delta += w * age_data["delta"]
                explanations.append(f"Age [{norm_age}: prev {int(age_data['composite']*100)}%, {age_data['delta']:+.3f}]")

        # Employment status factor
        if not is_skip(emp_val):
            emp_data = self.DEMOGRAPHIC_BENCHMARKS["employment"].get(emp_val)
            if not emp_data:
                # Case-insensitive search
                for k, v in self.DEMOGRAPHIC_BENCHMARKS["employment"].items():
                    if k.lower() == emp_val.lower():
                        emp_data = v
                        emp_val = k
                        break
            if emp_data:
                w = 0.40
                active_weights += w
                weighted_delta += w * emp_data["delta"]
                explanations.append(f"Employment [{emp_val}: prev {int(emp_data['composite']*100)}%, {emp_data['delta']:+.3f}]")

        # Gender factor
        if not is_skip(gender_val):
            gender_data = self.DEMOGRAPHIC_BENCHMARKS["gender"].get(gender_val)
            if not gender_data:
                for k, v in self.DEMOGRAPHIC_BENCHMARKS["gender"].items():
                    if k.lower() == gender_val.lower():
                        gender_data = v
                        gender_val = k
                        break
            if gender_data:
                w = 0.20
                active_weights += w
                weighted_delta += w * gender_data["delta"]
                explanations.append(f"Gender [{gender_val}: prev {int(gender_data['composite']*100)}%, {gender_data['delta']:+.3f}]")

        if active_weights == 0.0:
            return {
                "applied": False,
                "skipped": True,
                "reason": "No matched active demographic attributes",
                "delta": 0.0,
                "notes": "Demographic context skipped."
            }

        # Normalize across active weights, then apply conservative clinical calibration factor (0.5)
        normalized_raw = weighted_delta / active_weights
        clinical_calibration = 0.50
        calibrated_delta = round(normalized_raw * clinical_calibration, 4)
        # Bounded between -0.10 and +0.10 to ensure text semantics remain primary driver
        bounded_delta = max(-0.10, min(0.10, calibrated_delta))

        notes = (
            f"Global Flourishing Study Prior Context applied (N=202,898 across 22 countries). "
            f"Factors: {'; '.join(explanations)}. Net calibrated delta: {bounded_delta:+.3f}."
        )

        return {
            "applied": True,
            "skipped": False,
            "delta": bounded_delta,
            "raw_delta": normalized_raw,
            "notes": notes,
            "factors": {
                "age_group": age_val if not is_skip(age_val) else "Prefer not to say",
                "gender": gender_val if not is_skip(gender_val) else "Prefer not to say",
                "employment_status": emp_val if not is_skip(emp_val) else "Prefer not to say"
            }
        }

    def analyze_journal(self, text: str, demographic_context: dict = None, questionnaires: list = None, as_of=None) -> dict:
        """
        Profiles a journal entry.

        questionnaires: recent results [{'scale': 'PHQ-9', 'score': 16, 'date': datetime}, ...];
                        each counts only within its own recall period (see clinical_standards).
        as_of:          date the journal was written (default now), for re-analysing past journals.
        Returns:
            dict: {
                "level": overall tier (Minimal, Mild, Moderate, Severe),
                "score": risk index 0-1 (after demographic context),
                "base_score": risk index before demographic context,
                "primary_type": most likely type, "deciding_type": type that set the tier,
                "type_probabilities": {type: p}, "severity_probabilities": {level: p},
                "profile": full standards profile (types, per-type levels, reasons, evidence),
                "crisis_flag", "crisis_terms", "chunks_analyzed", "model_loaded", "model_version",
                "demographic_context": dict
            }
        """
        if not text or not text.strip():
            empty = build_profile("")
            return {
                "score": 0.0, "level": "Minimal", "base_score": 0.0, "base_level": "Minimal",
                "primary_type": None, "deciding_type": None, "type_probabilities": None,
                "severity_probabilities": None, "profile": empty, "crisis_flag": False, "crisis_terms": [],
                "chunks_analyzed": 0, "model_loaded": self.model is not None, "model_version": self.model_version,
                "demographic_context": {"applied": False, "skipped": True, "notes": "No text provided"},
            }

        crisis_terms = detect_crisis_language(text)
        type_probs = severity_probs = None
        chunks_analyzed = 0
        if self.model is not None:
            type_probs, severity_probs, chunks_analyzed = self._predict(clean_text(text))
            # Only Normal and the 8 profiled issues; a model with more type outputs (run 6 has 13) has the rest dropped
            type_probs = {t: p for t, p in type_probs.items() if t in MODEL_TYPES}

        profile = build_profile(text, type_probs, severity_probs, questionnaires, crisis_terms, now=as_of)
        overall = profile["overall"]
        level = overall["tier"]
        deciding = next((p for p in profile["profiles"] if p["type"] == overall["deciding_type"]), None)
        strength = deciding["probability"] if deciding and deciding["probability"] is not None else 0.5
        base_score = min(0.95, _TIER_FLOOR[level] + 0.2 * strength)
        if crisis_terms:
            base_score = max(base_score, 0.90)

        demo_eval = self.evaluate_demographic_context(demographic_context)
        final_score = base_score
        if demo_eval["applied"]:
            # Supporting context only: moves the index within limits, never the standards-based tier
            final_score = max(0.0, min(1.0, base_score + demo_eval["delta"]))

        return {
            "score": round(float(final_score), 2),
            "level": level,
            "base_score": round(float(base_score), 2),
            "base_level": level,
            "primary_type": overall["primary_type"],
            "deciding_type": overall["deciding_type"],
            "type_probabilities": type_probs,
            "severity_probabilities": severity_probs,
            "profile": profile,
            "crisis_flag": bool(crisis_terms),
            "crisis_terms": crisis_terms,
            "chunks_analyzed": chunks_analyzed,
            "model_loaded": self.model is not None,
            "model_version": self.model_version,
            "demographic_context": demo_eval,
        }

    def _predict(self, text: str):
        """
        Runs the model over the whole journal, not just its opening.
        The text is split into overlapping windows of the model's own length (self.max_len tokens).
        Type probabilities are averaged over the windows (the journal as a whole); the severity
        comes from the window with the highest expected severity, so distress written late in a
        long entry is not lost.
        Returns ({type: p}, {severity: p}, number of windows analysed).
        """
        token_ids = self.tokenizer(text, add_special_tokens=False, truncation=False)["input_ids"] or []
        size = self.max_len - 2               # content tokens per window; [CLS] and [SEP] take two
        stride = size - _WINDOW_OVERLAP
        windows = []
        start = 0
        while True:
            windows.append(token_ids[start:start + size])
            if start + size >= len(token_ids) or len(windows) >= _MAX_CHUNKS:
                break
            start += stride

        encoded = [self.tokenizer.build_inputs_with_special_tokens(w) for w in windows]
        batch = self.tokenizer.pad({"input_ids": encoded}, padding=True, return_tensors="tf")
        hidden = self.model(input_ids=batch["input_ids"], attention_mask=batch["attention_mask"],
                            training=False).last_hidden_state[:, 0].numpy()
        h = np.maximum(hidden @ self.heads["pre_W"] + self.heads["pre_b"], 0.0)
        type_p = tf.nn.softmax(h @ self.heads["type_W"] + self.heads["type_b"], axis=-1).numpy()
        sev_p = tf.nn.softmax(h @ self.heads["severity_W"] + self.heads["severity_b"], axis=-1).numpy()

        type_mean = type_p.mean(axis=0)
        expected = sev_p @ np.arange(sev_p.shape[1])
        sev_best = sev_p[int(np.argmax(expected))]
        types = {label: float(type_mean[i]) for i, label in enumerate(self.type_labels)}
        severity = {label: float(sev_best[i]) for i, label in enumerate(self.severity_labels)}
        return types, severity, len(windows)


if __name__ == "__main__":
    analyzer = RiskAnalyzer()
    sample = "I've been feeling extremely overwhelmed and having panic attacks every night. I don't know what to do."
    res = analyzer.analyze_journal(sample, {"age_group": "18–24", "gender": "Female",
                                            "employment_status": "Unemployed and looking for a job"})
    print(f"Level {res['level']}, index {res['score']}, primary type {res['primary_type']}, decided by {res['deciding_type']}")
    for p in res["profile"]["profiles"]:
        print(f"  {p['type']}: {p['tier']} ({p['standard_level']}), probability {p['probability']}")
