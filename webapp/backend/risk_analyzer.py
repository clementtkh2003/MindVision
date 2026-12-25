"""
MindVision AI Profiling Engine (types only, since 13 Dec 2026).

1. The profiling model (one DistilBERT encoder with a type output) reads the journal in overlapping windows of the
   length it was trained with and gives the probability of each type, averaged over the windows. Only Normal and the
   8 issues are kept (clinical_standards.MODEL_TYPES); a model with more type outputs (run 6 has 13) has the rest
   dropped, not spread over the others, so the 9 shown need not add up to 100%.
2. A journal opens a triage case only when
     - it uses crisis wording (_CRISIS_PATTERNS, or a 'Severe' group of warning_wording.WORDING: more suicide wording,
       harm to others, voices that give orders): level Severe, an urgent case, crisis contacts for the client; or
     - the model gives Suicidal risk at or above clinical_standards.SUICIDE_REVIEW_PROBABILITY (the suicide review
       flag), or it uses a warning sign of one of the types (a 'Moderate' group of warning_wording.WORDING, since
       19 Dec 2026, the user's choice): level Moderate, a case for review, crisis contacts for the client.
   The wording is checked whatever type the model reads. Otherwise the journal opens no case and has no level:
   MindVision does not grade journals.
3. Depression severity, shown only (since 19 Dec 2026, the user's choice): when Depression is the most likely type, the
   run 6 model (severity_run6/ inside the model folder; the deployed model from 3 to 14 Dec 2026) reads the journal's
   depression severity (Minimal / Mild / Moderate / Severe), learned from expert-rated depression posts (DepSign,
   DepSeverity). It reads windows of 128 tokens and takes the window with the highest expected severity, as it did when
   it was deployed. It is stored with the profile and shown to counselors; it opens no case and changes no level, so
   triage (point 2) is exactly as without it.
   Since 20 Dec 2026 (the user's choice) the client's background answers (age group, gender, employment) give a second
   reading beside it, "with background" (background_context.py: odds ratios from the Global Flourishing Study); it is
   computed after the severity and changes nothing else either.
The severity output, the rules engine that graded each issue from the text, the 0-1 risk index and its demographic
adjustment were removed on 13 Dec 2026 (the user's choice; point 3 brings back run 6's reading for display only); the
code as it was is in
D:\\Project Development\\MindVision_archive_20261202\\severity_removal_20261213.
"""
import json
import os
import re
import sys

import numpy as np
import tensorflow as tf
from transformers import AutoTokenizer, TFDistilBertModel

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clinical_standards  # noqa: E402  (SUICIDE_REVIEW_PROBABILITY is read at call time)
from clinical_standards import MODEL_TYPES  # noqa: E402
from text_cleaning import clean_text, straighten_quotes  # noqa: E402
from warning_wording import detect_warning_wording  # noqa: E402
import background_context  # noqa: E402

MODEL_DIR_NAME = "mindvision_profiler_v2"
PROFILE_VERSION = "3.3"   # 3.3: + severity.background (the client's background answers); 3.2: + warning_signs in the triage (per-type wording); 3.1: + depression severity (run 6) on Depression journals; 3.0: types and the triage reason
# only (2.x also had levels per type)
# Run 6's severity output, kept for display (point 3 above): a folder inside the model folder, the levels it gives, and
# the type whose journals get it.
SEVERITY_DIR_NAME = "severity_run6"
SEVERITY_LABELS = ["Minimal", "Mild", "Moderate", "Severe"]
SEVERITY_FOR_TYPE = "Depression"
SEVERITY_NOTE = ("Depression severity from the run 6 model (learned from depression posts rated by experts; 65% "
                 "accuracy on its validation posts). Shown for reference only: it opens no case and sets no level.")
# Window length in tokens: the model's own --max-len, read from its labels.json. MAX_SEQ_LENGTH is used only for a
# model whose labels.json does not give it.
MAX_SEQ_LENGTH = 128
# Consecutive windows share this many tokens.
_WINDOW_OVERLAP = 32
# 10,000 characters is roughly 2,500 tokens, so 40 windows covers the longest allowed journal.
_MAX_CHUNKS = 40
# A model folder may hold ensemble.json instead of a model: {"version": ..., "members": [model folders, relative to
# it]}. Type probabilities are then the mean of the members' (each reads the text its own way, with its own window
# length); the window count is the first member's.
ENSEMBLE_FILE = "ensemble.json"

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

NOTE = ("Probabilities from the MindVision model that the journal shows each type; they are not levels and not a "
        "diagnosis. A journal opens a triage case only for crisis wording, a warning sign of one of the types or the suicide "
        "review flag.")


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


def _windows(tokenizer, text, max_len):
    """Token windows over the whole text: max_len - 2 content tokens each, _WINDOW_OVERLAP shared, at most _MAX_CHUNKS."""
    token_ids = tokenizer(text, add_special_tokens=False, truncation=False)["input_ids"] or []
    size = max_len - 2                    # content tokens per window; [CLS] and [SEP] take two
    stride = size - _WINDOW_OVERLAP
    windows, start = [], 0
    while True:
        windows.append(token_ids[start:start + size])
        if start + size >= len(token_ids) or len(windows) >= _MAX_CHUNKS:
            break
        start += stride
    encoded = [tokenizer.build_inputs_with_special_tokens(w) for w in windows]
    return tokenizer.pad({"input_ids": encoded}, padding=True, return_tensors="tf"), len(windows)


class SeverityReader:
    """Run 6's depression severity output (display only; see point 3 of the module docstring)."""

    def __init__(self, model_dir):
        self.model_dir = model_dir
        self.model = self.tokenizer = self.heads = None
        self.meta = {}
        if not os.path.exists(os.path.join(model_dir, "heads.npz")):
            return
        try:
            with open(os.path.join(model_dir, "labels.json"), encoding="utf-8") as f:
                self.meta = json.load(f)
            if list(self.meta.get("severity_labels") or []) != SEVERITY_LABELS:
                raise ValueError("the severity model must give Minimal, Mild, Moderate and Severe")
            self.max_len = int(self.meta.get("max_len") or MAX_SEQ_LENGTH)
            with np.load(os.path.join(model_dir, "heads.npz")) as heads:
                self.heads = {k: heads[k] for k in ("pre_W", "pre_b", "severity_W", "severity_b")}
            self.tokenizer = AutoTokenizer.from_pretrained(model_dir)
            self.model = TFDistilBertModel.from_pretrained(os.path.join(model_dir, "encoder"))
            self.read("Warmup health probe")
            print("Depression severity model (run 6) loaded and pre-warmed.")
        except Exception as e:
            print(f"Error loading the depression severity model: {e}")
            self.model = self.tokenizer = self.heads = None

    @property
    def version(self):
        return self.meta.get("version", "2.1")

    def read(self, text: str) -> dict:
        """Depression severity of cleaned text (display only)."""
        batch, n = _windows(self.tokenizer, text, self.max_len)
        hidden = self.model(input_ids=batch["input_ids"],
                            attention_mask=batch["attention_mask"],
                            training=False).last_hidden_state[:, 0].numpy()
        h = np.maximum(hidden @ self.heads["pre_W"] + self.heads["pre_b"], 0.0)
        logits = h @ self.heads["severity_W"] + self.heads["severity_b"]
        p = tf.nn.softmax(logits, axis=-1).numpy()      # one row per window
        # window with the highest expected severity, as run 6 did when deployed
        best = p[int(np.argmax(p @ np.arange(p.shape[1])))]
        level = SEVERITY_LABELS[int(np.argmax(best))]
        probs = {l: round(float(v), 4) for l, v in zip(SEVERITY_LABELS, best)}
        return {"level": level, "probabilities": probs, "windows": n}


def _signs_text(signs):
    """'PTSD, reliving the trauma ("flashbacks"); ...' for the reason."""
    return "; ".join(f'{w["type"]}, {w["group"]} ("{w["phrase"]}")'
                     for w in signs)


def triage_decision(crisis_terms, suicidal_probability, cutoff=None,
                    warnings=None):
    """The journal's triage level and reason: crisis wording -> Severe;
    Suicidal risk >= cut-off or a type's warning sign (warning_wording,
    level 'Moderate') -> Moderate; else no case (level None). crisis_terms
    already holds the phrases of the 'Severe' warning groups."""
    if cutoff is None:
        cutoff = clinical_standards.SUICIDE_REVIEW_PROBABILITY
    flagged = (suicidal_probability is not None
               and suicidal_probability >= cutoff)
    warnings = list(warnings or [])
    signs = [w for w in warnings if w["level"] == "Moderate"]
    danger = [w for w in warnings if w["level"] == "Severe"]
    if crisis_terms:
        level = "Severe"
        reason = (f"Crisis wording ({', '.join(crisis_terms)}): "
                  "urgent review.")
        if danger:
            reason += f" Danger wording: {_signs_text(danger)}."
    elif flagged or signs:
        level = "Moderate"
        parts = []
        if flagged:
            parts.append(
                f"The model gives Suicidal risk "
                f"{suicidal_probability:.0%} (review flag from "
                f"{cutoff:.0%}; a MindVision flag, not a C-SSRS "
                "level): ask directly about suicidal thoughts.")
        if signs:
            parts.append(f"Warning signs: {_signs_text(signs)}: review.")
        reason = " ".join(parts)
    else:
        level = None
        reason = ("No crisis wording, no warning sign and Suicidal risk "
                  "below the review flag: no triage case.")
    return {"level": level, "opens_case": level is not None, "crisis": bool(crisis_terms),
            "crisis_terms": list(crisis_terms or []), "warning_signs": warnings, "reason": reason,
            "suicide_review": {"probability": None if suicidal_probability is None else round(float(suicidal_probability), 4),
                               "cutoff": cutoff, "flagged": bool(flagged)}}


class RiskAnalyzer:
    def __init__(self, model_dir=None):
        self.model_dir = model_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", MODEL_DIR_NAME)
        self.tokenizer = None
        self.model = None            # the DistilBERT encoder
        self.heads = None
        self.meta = {}
        self.max_len = MAX_SEQ_LENGTH
        self.type_labels = []
        self.members = []            # the member analyzers of an ensemble folder (empty for a single model)
        self.heads_files = []        # the heads.npz file(s) the probabilities come from
        self.severity = None         # run 6's depression severity reader (display only), if the folder has one
        self._load_model()
        if self.model is not None and not self.members:
            reader = SeverityReader(os.path.join(self.model_dir, SEVERITY_DIR_NAME))
            self.severity = reader if reader.model is not None else None

    @property
    def model_version(self):
        return self.meta.get("version", "2.0") if self.model is not None else "no-model"

    def _load_model(self):
        if os.path.exists(os.path.join(self.model_dir, ENSEMBLE_FILE)):
            return self._load_ensemble()
        heads_path = os.path.join(self.model_dir, "heads.npz")
        if not os.path.exists(heads_path):
            print(f"Warning: profiling model not found in {self.model_dir}. Only crisis wording is checked (no probabilities).")
            return
        try:
            print("Loading the MindVision profiling model...")
            with open(os.path.join(self.model_dir, "labels.json"), encoding="utf-8") as f:
                self.meta = json.load(f)
            if self.meta.get("heads") == "severity":
                raise ValueError("a severity-only model has no trained type output")
            self.max_len = int(self.meta.get("max_len") or MAX_SEQ_LENGTH)
            self.type_labels = list(self.meta.get("type_labels") or [])
            if not self.type_labels:
                raise ValueError("labels.json has no type_labels (a model saved mid-training)")
            with np.load(heads_path) as heads:   # a model trained with severity also has severity_W/b; not read
                self.heads = {k: heads[k] for k in ("pre_W", "pre_b", "type_W", "type_b")}
            self.heads_files = [heads_path]
            self.tokenizer = AutoTokenizer.from_pretrained(self.model_dir)
            self.model = TFDistilBertModel.from_pretrained(os.path.join(self.model_dir, "encoder"))
            self.predict_types("Warmup health probe")
            print("Profiling model loaded and pre-warmed.")
        except Exception as e:
            print(f"Error loading profiling model: {e}")
            self.model = self.tokenizer = self.heads = None

    def _load_ensemble(self):
        try:
            with open(os.path.join(self.model_dir, ENSEMBLE_FILE), encoding="utf-8") as f:
                self.meta = json.load(f)
            if self.meta.get("severity_member") or self.meta.get("triage_from_severity_member"):
                raise ValueError("severity members were removed on 13 Dec 2026; this folder needs the archived code")
            members = [RiskAnalyzer(os.path.normpath(os.path.join(self.model_dir, m))) for m in self.meta["members"]]
            if not members or any(m.model is None or m.members for m in members):
                raise ValueError("every member must be a single model that loads")
            first = members[0]
            if any(list(m.type_labels) != list(first.type_labels) for m in members):
                raise ValueError("the members have different type labels")
            self.members = members
            # The first member's parts, so code that checks for a loaded model still works; predict_types uses the members
            self.model, self.tokenizer, self.heads, self.max_len = first.model, first.tokenizer, first.heads, first.max_len
            self.type_labels = list(first.type_labels)
            self.heads_files = [f for m in members for f in m.heads_files]
            print(f"Profiling ensemble loaded: {len(members)} type models.")
        except Exception as e:
            print(f"Error loading profiling ensemble: {e}")
            self.members = []
            self.model = self.tokenizer = self.heads = None

    def analyze_journal(self, text: str, background: dict = None) -> dict:
        """
        Profiles a journal entry.
        Returns:
            dict: {
                "level": "Severe" (crisis wording), "Moderate" (suicide review flag or a warning sign) or None
                         (no triage case),
                "opens_case": bool, "reason": why the level was set,
                "primary_type": most likely type, "type_probabilities": {type: p} (Normal + 8, None without a model),
                "crisis_flag", "crisis_terms", "warning_signs": [{type, group, level, phrase}],
                "suicide_review": {"probability", "cutoff", "flagged"},
                "severity": run 6's depression severity {"level", "probabilities", "windows", ...} when Depression is
                            the most likely type and the severity model is loaded, else None (display only); with
                            "background" (background_context.adjust) when background = the client's answers
                            {age_group, gender, employment_status} has one with a figure,
                "profile": what is stored with the journal (PROFILE_VERSION), "chunks_analyzed", "model_loaded",
                "model_version"
            }
        """
        text = text or ""
        crisis_terms = detect_crisis_language(text)
        warnings = detect_warning_wording(text)
        # the 'Severe' warning groups count as crisis wording
        crisis_terms += [w["phrase"] for w in warnings if w["level"] == "Severe" and w["phrase"] not in crisis_terms]
        type_probs, chunks_analyzed = None, 0
        cleaned = clean_text(text) if text.strip() else ""
        if self.model is not None and text.strip():
            probs, chunks_analyzed = self.predict_types(cleaned)
            # Only Normal and the 8 profiled issues; a model with more type outputs (run 6 has 13) has the rest dropped
            type_probs = {t: p for t, p in probs.items() if t in MODEL_TYPES}
        triage = triage_decision(crisis_terms, type_probs.get("Suicidal risk") if type_probs else None,
                                 warnings=warnings)
        ranked = sorted((type_probs or {}).items(), key=lambda kv: -kv[1])
        primary = ranked[0][0] if ranked else None
        # Display only: read after the triage decision and never passed to it
        severity = None
        if primary == SEVERITY_FOR_TYPE and self.severity is not None:
            severity = {"scale": "depression",
                        "model": f"run 6 (v{self.severity.version})",
                        **self.severity.read(cleaned), "note": SEVERITY_NOTE}
            # Display only as well: the background answers shift this reading, never the triage above
            shifted = background_context.adjust(severity["probabilities"], background)
            if shifted:
                severity["background"] = shifted
        profile = {
            "version": PROFILE_VERSION,
            "types": [{"type": t, "probability": round(float(p), 4)} for t, p in ranked],
            "primary_type": primary,
            "triage": {k: triage[k] for k in ("level", "crisis", "crisis_terms", "warning_signs", "reason",
                                              "suicide_review")},
            "severity": severity,
            "note": NOTE,
        }
        return {
            "level": triage["level"],
            "opens_case": triage["opens_case"],
            "reason": triage["reason"],
            "primary_type": primary,
            "type_probabilities": type_probs,
            "crisis_flag": triage["crisis"],
            "crisis_terms": crisis_terms,
            "warning_signs": warnings,
            "suicide_review": triage["suicide_review"],
            "severity": severity,
            "profile": profile,
            "chunks_analyzed": chunks_analyzed,
            "model_loaded": self.model is not None,
            "model_version": self.model_version,
        }

    def predict_types(self, text: str):
        """
        ({type: p} over all the model's type outputs, number of windows analysed) for cleaned text.
        Runs the model over the whole journal, not just its opening: the text is split into overlapping windows of the
        model's own length (self.max_len tokens) and the type probabilities are averaged over the windows (the journal
        as a whole). An ensemble averages its members' type probabilities and gives the first member's window count.
        """
        if self.members:
            outs = [m.predict_types(text) for m in self.members]
            return {label: float(np.mean([o[0][label] for o in outs])) for label in self.type_labels}, outs[0][1]
        batch, n_windows = _windows(self.tokenizer, text, self.max_len)
        hidden = self.model(input_ids=batch["input_ids"], attention_mask=batch["attention_mask"],
                            training=False).last_hidden_state[:, 0].numpy()
        h = np.maximum(hidden @ self.heads["pre_W"] + self.heads["pre_b"], 0.0)
        type_p = tf.nn.softmax(h @ self.heads["type_W"] + self.heads["type_b"], axis=-1).numpy()
        type_mean = type_p.mean(axis=0)
        return {label: float(type_mean[i]) for i, label in enumerate(self.type_labels)}, n_windows


if __name__ == "__main__":
    analyzer = RiskAnalyzer()
    sample = "I've been feeling extremely overwhelmed and having panic attacks every night. I don't know what to do."
    res = analyzer.analyze_journal(sample)
    print(f"Triage: {res['level'] or 'no case'} ({res['reason']}); most likely {res['primary_type']}")
    for t in res["profile"]["types"]:
        print(f"  {t['type']}: {t['probability']:.1%}")
    if res["severity"]:
        print(f"Depression severity (run 6, display only): {res['severity']['level']}")
