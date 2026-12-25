"""Warning wording for every type (since 19 Dec 2026, the user's choice): used by risk_analyzer.triage_decision.

Picked from the phrases that set each type's training posts apart (crisis_wording_study.py mine ->
models/crisis_wording_study/mined_phrases.json) and the signs each standard lists (clinical_standards._SIGNS); phrases
that only name a condition were left out. Measured before it was added (crisis_wording_study.py measure ->
models/crisis_wording_study/measurement.json; six patterns were tightened after they caught everyday posts in the
validation Normal and Hasan control posts, so those false-alarm figures are not a blind check).

WORDING = {type: {group: (level, [regex, ...])}}. A 'Severe' group is danger wording and counts as crisis wording
(an urgent case); a 'Moderate' group is a warning sign that opens a case for review, like the suicide review flag.
The check is the same whatever type the model reads. Patterns work on the raw journal (apostrophes, punctuation) and
on the cleaned training text (contractions written out, no punctuation), so each contraction is listed in both forms.
A regular expression does not see negation ("I don't hear voices" still matches).
"""
import re

CANT = r"(?:can'?t|cannot|can not)"
DONT = r"(?:don'?t|do not)"
IM = r"(?:i'?m|i am)"
HAVENT = r"(?:haven'?t|have not|havent)"
DAYS = r"(?:days|a week|weeks|\d+\s+days|two days|three days)"

WORDING = {
    'Any type': {
        # harm to other people (not covered by the current list)
        'harm to others': ('Severe', [
            r"\b(?:want|going|gonna|plan(?:ning)?)\s+to\s+(?:kill|hurt|stab|shoot)\s+(?:him|her|them|someone|somebody|people|my\s+(?:dad|mom|mum|father|mother|husband|wife|boyfriend|girlfriend|brother|sister|son|daughter|boss))\b",
            r"\b(?:kill|hurt)\s+(?:someone|somebody)\b",
            r"\bshoot\s+up\s+(?:the|my|a)\s+(?:school|class|office|workplace)\b",
        ]),
    },
    'Suicidal risk': {
        # suicide wording the current list misses (tested 19 Dec 2026)
        'more suicide wording': ('Severe', [
            r"\bwish\s+(?:i|that\s+i)\s+(?:was|were|could\s+be)\s+dead\b",
            r"\b(?:i'?d|i\s+would)\s+rather\s+be\s+dead\b",
            r"\bwish\s+i\s+(?:could|would)\s+(?:just\s+)?die\b",
            r"\b" + DONT + r"\s+want\s+to\s+(?:be\s+here|exist)\s+anymore\b",
            r"\bhang(?:ing)?\s+my\s*self\b",
            r"\b(?:slit|cut)\s+my\s+wrists?\b",
            r"\bjump(?:ing)?\s+off\s+(?:a|the|this)\s+(?:bridge|building|roof|cliff)\b",
            r"\bunalive\b",
            r"\b(?:never|not)\s+wake\s+up\s+again\b",
        ]),
        'feeling a burden': ('Moderate', [
            r"\b(?:am|i'?m|being|feel\s+like)\s+(?:such\s+)?a\s+burden\b",
            r"\bbetter\s+off\s+without\s+me\b",
        ]),
    },
    'Depression': {
        'cannot function': ('Moderate', [
            CANT + r"\s+(?:even\s+)?get\s+out\s+of\s+bed\b",
            r"\b" + HAVENT + r"\s+(?:left|gotten\s+out\s+of|got\s+out\s+of)\s+(?:my\s+)?(?:bed|room|house)\s+(?:in|for)\s+" + DAYS,
            r"\b(?:stopped|stop)\s+eating\b",
            r"\b" + HAVENT + r"\s+(?:eaten|showered)\s+(?:in|for)\s+" + DAYS,
            CANT + r"\s+function\b",
        ]),
        'hopeless or worthless': ('Moderate', [
            r"\b(?:feel|feeling|am|i'?m)\s+(?:so\s+|completely\s+|totally\s+)?(?:hopeless|worthless)\b",
            r"\bno\s+point\s+(?:in\s+)?(?:living|anything|life|going\s+on|trying)\b",
            r"\bnothing\s+matters\s+anymore\b",
            r"\bgiven\s+up\s+on\s+(?:life|everything|myself)\b",
        ]),
    },
    'Anxiety': {
        'panic that does not stop': ('Moderate', [
            r"\bpanic\s+attacks?\s+(?:every\s+(?:day|night)|daily|all\s+the\s+time|constantly|nonstop|non\s+stop)\b",
            r"\b(?:every\s+day|daily)\s+panic\s+attacks?\b",
            CANT + r"\s+(?:stop\s+shaking|breathe)\b",
        ]),
        'cannot leave the house': ('Moderate', [
            CANT + r"\s+(?:even\s+)?leave\s+(?:the|my)\s+(?:house|home|room|apartment)\b",
            r"\b" + HAVENT + r"\s+left\s+(?:the|my)\s+(?:house|home|apartment)\s+(?:in|for)\s+" + DAYS,
        ]),
    },
    'Stress': {
        'cannot cope': ('Moderate', [
            CANT + r"\s+cope\b",
            r"\b(?:at|reached|hit|hitting|reaching)\s+(?:my|a|the)\s+breaking\s+point\b",
            r"\b(?:i'?m|i\s+am|i\s+feel|having|had|verge\s+of)\s+(?:a\s+)?(?:nervous|mental)\s+breakdown\b",
            r"\b(?:i'?m|i\s+am|my\s+life\s+is|everything\s+is)\s+falling\s+apart\b",
            r"\b(?:i'?m|i\s+am|i\s+feel|feeling)\s+(?:so\s+|completely\s+|totally\s+)overwhelmed\b",
            CANT + r"\s+handle\s+(?:it|this|anything)\s+anymore\b",
        ]),
    },
    'Substance use': {
        'losing control of use': ('Moderate', [
            r"\brelaps(?:ed|e|ing)\b",
            r"\bwithdrawal\s+symptoms\b", r"\b(?:in|going\s+through|through|having|had|bad)\s+withdrawals?\b",
            r"\bblacked\s+out\b", r"\bblack\s*out\s+drunk\b", r"\b(?:had|have|having|get|getting)\s+(?:a\s+)?blackouts?\b",
            r"\b(?:drink|drinking|drunk|high)\s+(?:every\s+(?:day|night)|all\s+day|daily)\b",
            CANT + r"\s+stop\s+(?:drinking|using|smoking|taking)\b",
            r"\b(?:drunk\s+driving|drove\s+drunk|driving\s+drunk|drove\s+high)\b",
            r"\bshoot(?:ing)?\s+up\s+(?:heroin|meth|drugs|dope)\b",
        ]),
    },
    'Psychosis': {
        'voices that give orders': ('Severe', [
            r"\bvoices?\s+(?:are\s+|is\s+|keep\s+)?(?:telling|told|tell|commanding|ordering)\s+me\s+to\s+(?:kill|hurt|harm|jump|die|end)\b",
        ]),
        'hallucinations or paranoia': ('Moderate', [
            r"\b(?:hear|hearing|heard)\s+voices\b",
            r"\bvoices\s+in\s+my\s+head\b",
            r"\bvoices?\s+(?:are\s+|is\s+|keep\s+)?(?:telling|told)\s+me\b",
            r"\b(?:seeing|see)\s+things\s+(?:that\s+)?(?:are\s+not|aren'?t|that\s+aren'?t)\s+there\b",
            r"\b(?:watching|following)\s+me\b",
            r"\bout\s+to\s+get\s+me\b",
            r"\b(?:they|someone|somebody|people|he|she|it)\s+(?:is\s+|are\s+|can\s+|keeps?\s+)?(?:reading|read|controlling|control)\s+my\s+(?:mind|thoughts)\b",
            r"\bpsychotic\s+(?:episode|break)\b",
        ]),
    },
    'Bipolar': {
        'mania signs': ('Moderate', [
            r"\b" + HAVENT + r"\s+slept\s+(?:in|for)\s+" + DAYS,
            r"\bno\s+sleep\s+(?:in|for)\s+" + DAYS,
            r"\b(?:am|i'?m|being|feel|going)\s+(?:so\s+|really\s+)?manic\b",
            r"\bmanic\s+episode\b",
            r"\bspen[dt](?:ing)?\s+all\s+(?:my|our)\s+(?:money|savings)\b",
            r"\bspending\s+spree\b",
            r"\b(?:stopped|stop|off)\s+(?:taking\s+)?my\s+(?:meds|medication|lithium)\b",
        ]),
    },
    'PTSD': {
        'reliving the trauma': ('Moderate', [
            r"\bflashbacks?\b",
            r"\bnightmares\s+(?:every\s+night|all\s+the\s+time|constantly)\b",
            r"\bnight\s+terrors\b",
            r"\b(?:i|i'?ve|i\s+have|i\s+keep|keep)\s+(?:been\s+)?dissociat(?:e|ed|ing)\b", r"\bdissociation\b", r"\bdissociative\b",
            r"\breliv(?:e|ed|ing)\b",
        ]),
        'abuse or assault': ('Moderate', [
            r"\b(?:i\s+was|i\s+got|i'?ve\s+been|i\s+have\s+been|i'?m\s+being|i\s+am\s+being)\s+(?:raped|sexually\s+(?:assaulted|abused)|molested|abused)\b",
            r"\b(?:raped|molested|sexually\s+(?:assaulted|abused)|abused)\s+me\b",
        ]),
    },
}


_COMPILED = [(t, g, lvl, re.compile("|".join(p), re.IGNORECASE)) for t, groups in WORDING.items()
             for g, (lvl, p) in groups.items()]


def detect_warning_wording(text):
    """[{type, group, level, phrase}] for each wording group the text matches (first match per group; text with
    straightened apostrophes)."""
    if not text:
        return []
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    found = []
    for t, g, lvl, rx in _COMPILED:
        m = rx.search(text)
        if m:
            found.append({"type": t, "group": g, "level": lvl, "phrase": m.group(0).lower()})
    return found
