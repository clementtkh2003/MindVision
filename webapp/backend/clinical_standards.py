"""
MindVision standards engine: turns a journal into a severity level per mental health type,
with the reasons and the sentences that support them.

No clinical body publishes cut-offs for grading severity from free text, so each type uses the
severity rule of its own published standard, applied to the symptoms the journal describes:

  Depression            ICD-10 depressive episode count rule (Malaysia CPG), DEPTWEET text levels
                        (Kabir et al., 2023), PHQ-9 and DASS-21 bands
  Anxiety               GAD-7 symptom items and bands (Spitzer et al., 2006), DASS-21 anxiety bands
  Stress                DASS-21 stress items and bands (Lovibond & Lovibond, 1995)
  Suicidal risk         C-SSRS screener steps (Posner et al., 2011), UMD/CLPsych risk signs (Shing et al., 2018)
  Bipolar               DSM-5-TR manic episode criteria B1-B7 and severity specifiers
  Personality disorder  ICD-11 personality disorder severity levels
  PTSD                  DSM-5-TR symptom clusters B-E as used by the PCL-5 (screen; no severity levels)
  Eating disorder       DSM-5-TR frequency and BMI specifiers, SCOFF screen (Morgan et al., 1999)
  Substance use         DSM-5-TR substance use disorder criteria count (2-3 mild, 4-5 moderate, 6+ severe)
  ADHD                  DSM-5-TR inattention and hyperactivity-impulsivity symptoms
  Autism                DSM-5-TR support levels 1-3
  Psychosis             DSM-5 Clinician-Rated Dimensions of Psychosis Symptom Severity

Every level is mapped onto MindVision's four tiers (Minimal, Mild, Moderate, Severe). Screens that
have no severity levels (PCL-5, SCOFF) only flag a client for counselor review: a positive pattern
counts as Moderate so that a counselor sees it. ADHD and autism describe support needs, not acute
risk, so they are shown to the counselor but do not raise the triage tier. When the model reads
Suicidal risk (SUICIDE_REVIEW_PROBABILITY) but no suicide wording is found, the journal also counts
as Moderate so that a counselor reviews it.
The result supports a counselor's judgement; it is not a diagnosis.
"""
import os
import re
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from text_cleaning import straighten_quotes  # noqa: E402

TIERS = ['Minimal', 'Mild', 'Moderate', 'Severe']
RANK = {t: i for i, t in enumerate(TIERS)}
NON_RISK_TYPES = {'ADHD', 'Autism'}       # support needs, not acute risk
# Suicidal risk probability from which a counselor reviews the journal even when no suicide wording is found.
# Highest F2 score on the validation split (choose_suicide_cutoff.py); a MindVision flag, not a published cut-off.
SUICIDE_REVIEW_PROBABILITY = 0.20

# ---------------------------------------------------------------- text helpers
_SENTENCE_RE = re.compile(r'(?<=[.!?])\s+|\n+')
_CLAUSE_RE = re.compile(r'\b(?:but|and|so|because|though|although|yet)\b|[,;:]', re.IGNORECASE)
_NEGATORS = {'not', 'no', 'never', "don't", 'dont', "didn't", 'didnt', "isn't", "wasn't", "aren't",
             "won't", 'nor', 'without', 'hardly', "doesn't", "haven't", "hasn't", 'barely'}
_PAST_RE = re.compile(r'\b(?:used to|years ago|in the past|back then|when i was (?:a )?(?:kid|child|younger|teen)|'
                      r'before (?:my|the) (?:meds|medication|treatment)|no longer|not anymore|anymore)\b', re.IGNORECASE)


# The patterns are written with contractions; people also write them out in full ("do not" for "don't")
_FULL_FORMS = {"can'?t": r"(?:can'?t|can\s?not)", "won'?t": r"(?:won'?t|will\s+not)",
               **{f"{v}n'?t": rf"(?:{v}n'?t|{v}\s+not)" for v in ('do', 'is', 'are', 'was', 'were', 'have', 'could')}}
_FULL_FORMS_RE = re.compile('|'.join(re.escape(k) for k in _FULL_FORMS))


def P(*patterns):
    return [re.compile(_FULL_FORMS_RE.sub(lambda m: _FULL_FORMS[m.group(0)], p), re.IGNORECASE) for p in patterns]


def sentences(text):
    return [s.strip() for s in _SENTENCE_RE.split(straighten_quotes(text or '')) if s and s.strip()]


def _negated(sentence, start):
    """True when a negation word sits just before the match, in the same clause."""
    before = _CLAUSE_RE.split(sentence[:start])[-1]
    words = re.findall(r"[a-z']+", before.lower())[-3:]
    return any(w in _NEGATORS for w in words)


def _quote(sentence, limit=220):
    return sentence if len(sentence) <= limit else sentence[:limit - 1].rstrip() + '…'


_FIRST_PERSON_RE = re.compile(r"\b(?:i|i'm|im|i've|ive|i'd|i'll|me|my|myself|mine)\b", re.IGNORECASE)


def find(sents, patterns, allow_negated=False, first_person=False):
    """First sentence (and match) where any pattern occurs, or None.
    first_person=True skips sentences about other people ("don't kill yourself", "my friend is suicidal")."""
    for s in sents:
        if first_person and not _FIRST_PERSON_RE.search(s):
            continue
        for p in patterns:
            for m in p.finditer(s):
                if allow_negated or not _negated(s, m.start()):
                    return s, m
    return None


def match_items(sents, items):
    """items: list of (key, label, ref, patterns). Returns {key: {label, ref, quote, sentence}}."""
    found = {}
    for key, label, ref, patterns in items:
        hit = find(sents, patterns)
        if hit:
            found[key] = {'label': label, 'ref': ref, 'quote': _quote(hit[0]), 'past': bool(_PAST_RE.search(hit[0]))}
    return found


# ---------------------------------------------------------------- shared signals
IMPAIRMENT = P(
    r"\b(?:can'?t|cannot|couldn'?t|unable to|struggl\w* to)\s+(?:go|get|make it)\s+to\s+(?:work|school|class|classes|uni|university|college|lectures?)\b",
    r"\b(?:stopped|quit|gave up)\s+going\s+to\s+(?:my\s+)?(?:work|school|class|classes|uni|university|college|lectures?|the office)\b",
    r"\b(?:missed|missing|skipp\w+)\s+(?:work|school|classes|class|lectures?|shifts?|exams?|deadlines?)\b",
    r"\b(?:fail(?:ing|ed)?)\s+(?:my\s+)?(?:classes|exams?|subjects|courses?|modules?|semester)\b",
    r"\b(?:lost|losing)\s+my\s+job\b|\bgot\s+fired\b|\bcalling\s+in\s+sick\b",
    r"\b(?:can'?t|cannot|couldn'?t|unable to)\s+(?:function|cope|get out of bed|leave (?:the|my) (?:house|room|bed)|do anything|take care of (?:myself|my)|look after (?:myself|my))\b",
    r"\b(?:stay(?:ed|ing)?|lying|lay)\s+in\s+bed\s+all\s+day\b",
    r"\bhaven'?t\s+(?:showered|eaten|left (?:the|my) (?:house|room)|been to (?:work|class|school))\b",
    r"\b(?:isolat\w+|shut(?:ting)?)\s+myself\s+(?:off|away|in)?\b|\bpush(?:ing|ed)?\s+(?:everyone|people|my friends|my family)\s+away\b",
    r"\b(?:grades?|marks|work)\s+(?:are|is|have been|has been)?\s*(?:dropping|slipping|falling|suffering)\b",
    r"\b(?:neglect\w*)\s+(?:my|everything)\b|\bruin(?:ing|ed)\s+my\s+(?:life|relationship|marriage|career)\b",
)
DURATION = P(
    r"\bfor\s+(?:weeks|months|years|a long time|ages|so long)\b",
    r"\b(?:for|over|in)\s+the\s+(?:past|last)\s+(?:few\s+|couple\s+of\s+|two\s+|three\s+|several\s+)?(?:weeks|months|years)\b",
    r"\b(?:every|each)\s+(?:single\s+)?(?:day|night|morning)\b|\bnearly every day\b|\bmost days\b",
    r"\b(?:all|most)\s+(?:of\s+)?the\s+time\b|\bconstantly\b|\bnon-?stop\b|\bsince\s+(?:last\s+)?(?:month|year|summer|semester|christmas)\b",
)
PSYCHOTIC = P(
    r"\b(?:hear|hearing|heard)\s+(?:voices|whispers|someone (?:talking|calling) (?:to me|my name) when)\b",
    r"\bvoices?\s+(?:in my head|tell(?:s|ing)? me|told me|keep (?:telling|saying)|say(?:ing)?)\b",
    r"\b(?:see|seeing|saw)\s+(?:things|people|shadows|figures|faces)\s+(?:that\s+)?(?:aren'?t|weren'?t|nobody else|no one else|others can'?t)\b",
    r"\bhallucinat\w*\b",
)

# C-SSRS screener steps (wish to be dead -> plan) plus behaviour, and UMD/CLPsych risk signs
SUICIDE_STEPS = [
    ('wish_dead', 'Wish to be dead (C-SSRS 1)', P(
        r"\bwish\s+(?:i\s+)?(?:was|were|could be)\s+dead\b",
        r"\bwish\s+i\s+(?:wasn'?t|weren'?t)\s+(?:here|alive|born)\b|\bwish\s+i\s+(?:had\s+)?never\s+(?:been\s+born|existed)\b",
        r"\bdon'?t\s+want\s+to\s+(?:be\s+alive|live|exist|be here|wake up)(?:\s+anymore)?\b",
        r"\bbetter\s+off\s+dead\b|\bhope\s+i\s+(?:don'?t|never)\s+wake\s+up\b|\b(?:want|wish)\s+to\s+(?:disappear|vanish)\s+forever\b",
        r"\b(?:life|living)\s+(?:isn'?t|is\s+no\s+longer)\s+worth\s+(?:it|living)\b|\bno\s+reason\s+to\s+live\b",
    )),
    ('thoughts', 'Thoughts of suicide (C-SSRS 2)', P(
        r"\bsuicid(?:e|al|ality)\b", r"\bkill(?:ing)?\s+my\s*self\b", r"\bend(?:ing)?\s+(?:my|this)\s+life\b",
        r"\bend\s+it\s+all\b", r"\btake\s+my\s+(?:own\s+)?life\b", r"\b(?:want|wanting)\s+to\s+die\b|\bwanna\s+die\b",
        r"\bthink(?:ing)?\s+(?:about|of)\s+(?:dying|death|ending it|not being here)\b",
    )),
    ('method', 'Thinking about a method (C-SSRS 3)', P(
        r"\b(?:overdos\w*|hang(?:ing)?\s+myself|jump(?:ing)?\s+(?:off|from|in front of)|slit(?:ting)?\s+my\s+wrists?|cut(?:ting)?\s+my\s+wrists?)\b",
        r"\b(?:how|ways?|easiest way|best way)\s+to\s+(?:kill myself|end (?:it|my life)|die)\b",
        r"\b(?:pills|rope|noose|bridge|gun|razor|blade|bleach)\b.{0,40}\b(?:end it|die|kill myself|do it|be done)\b",
    )),
    ('intent', 'Some intent to act (C-SSRS 4)', P(
        r"\b(?:going to|gonna|will|ready to|decided to|about to)\s+(?:kill myself|end (?:it|it all|my life)|take my (?:own\s+)?life|do it tonight)\b",
        r"\btonight\s+is\s+the\s+night\b|\bthis\s+is\s+(?:my\s+)?goodbye\b|\b(?:i'?m|i\s+am)\s+done\s+with\s+(?:life|living)\b",
    )),
    ('plan', 'A plan with intent (C-SSRS 5)', P(
        r"\b(?:plan(?:ned|ning)?|planning out)\s+(?:to|how|when|my)\s+(?:kill|end|die|suicide|death|it)\b",
        r"\b(?:wrote|written|writing)\s+(?:a|my)\s+(?:suicide\s+)?(?:note|letter|goodbye)\b",
        r"\b(?:bought|got|saved|saving|stockpil\w*|collected|hoard\w*)\s+(?:up\s+)?(?:pills|tablets|a rope|rope|a gun|a razor)\b",
        r"\b(?:set|picked|chose)\s+a\s+date\b|\bgiv(?:e|ing)\s+(?:away\s+)?(?:my|all my)\s+(?:things|stuff|belongings)\s+away\b|\bgiving\s+away\s+my\s+(?:things|stuff|belongings)\b",
    )),
]
SUICIDE_BEHAVIOUR = P(
    r"\b(?:tried|attempted|attempting|try)\s+(?:to\s+)?(?:kill myself|suicide|end (?:it|my life)|take my (?:own\s+)?life|overdose|hang myself)\b",
    r"\b(?:suicide|suicidal)\s+attempts?\b|\battempt(?:ed)?\s+suicide\b",
    r"\b(?:took|swallowed|downed)\s+(?:a\s+bunch\s+of|all\s+(?:my|the)|too\s+many|a\s+lot\s+of|\d+)\s+(?:pills|tablets|sleeping pills|paracetamol|panadol)\b",
    r"\b(?:cut|cutting|burn(?:ed|t|ing)?|hurt(?:ing)?|harm(?:ed|ing)?)\s+myself\b|\bself[\s-]?harm(?:ed|ing)?\b|\brelapsed\s+on\s+(?:self[\s-]?harm|cutting)\b",
)
RECENT_RE = re.compile(r'\b(?:last night|yesterday|today|tonight|this (?:morning|week|month|weekend)|'
                       r'(?:a few|two|three|couple of) (?:days|weeks) ago|recently|just now|earlier)\b', re.IGNORECASE)
RISK_SIGNS = [
    ('burden', 'Feeling like a burden (UMD: thoughts)', P(
        r"\b(?:i'?m|i am|feel like)\s+(?:just\s+)?a\s+burden\b|\b(?:everyone|they|my family|people)\s+(?:would\s+be|are|is)\s+better\s+off\s+without\s+me\b")),
    ('hopeless', 'Hopelessness that things will get better (UMD: feelings)', P(
        r"\bnothing\s+(?:will|is going to)\s+(?:ever\s+)?(?:get|be)\s+better\b|\b(?:it|things|life)\s+(?:will|won'?t)\s+never\s+get\s+better\b",
        r"\bno\s+way\s+out\b|\bno\s+point\s+(?:in\s+)?(?:anything|living|trying|going on)\b|\bwhat(?:'?s|\s+is)\s+the\s+point\b|\bhopeless\b|\bgiving\s+up\s+on\s+(?:life|everything)\b")),
    ('isolation', 'Cut off from other people (UMD: context)', P(
        r"\b(?:no\s*one|nobody)\s+(?:cares|would (?:care|notice|miss me))\b|\b(?:completely|totally|all)\s+alone\b|\bno\s+one\s+to\s+talk\s+to\b")),
    ('past_attempt', 'A previous suicide attempt (UMD: context)', P(
        r"\b(?:have|had|i'?ve)\s+(?:attempted|tried)\s+(?:suicide\s+)?(?:before|twice|in the past|\w+ times)\b|\bprevious\s+(?:suicide\s+)?attempts?\b|\blast\s+(?:suicide\s+)?attempt\b")),
]


# ---------------------------------------------------------------- per-type symptom items
# (key, label shown to the counselor, reference to the standard's item, patterns)
DEPRESSION_TYPICAL = [
    ('low_mood', 'Depressed mood', 'PHQ-9 item 2; ICD-10 typical symptom', P(
        r"\b(?:feel|feeling|felt|been|i'?m|i am|so|always)\s+(?:so\s+|really\s+|very\s+|extremely\s+|completely\s+)?(?:depressed|down|sad|empty|miserable|numb|low|blue|down-hearted)\b",
        r"\b(?:can'?t|cannot)\s+stop\s+crying\b|\bcry(?:ing)?\s+(?:all the time|every day|every night|myself to sleep)\b|\bcried\s+(?:all day|every night|myself to sleep)\b")),
    ('anhedonia', 'Loss of interest or pleasure', 'PHQ-9 item 1; ICD-10 typical symptom', P(
        r"\b(?:lost|losing|no|zero)\s+(?:all\s+)?(?:interest|motivation|joy|pleasure|enthusiasm)\b",
        r"\b(?:don'?t|can'?t|no longer)\s+(?:enjoy|care about|feel like doing|get excited about)\s+(?:anything|things|stuff|what i used to|my hobbies)\b",
        r"\bnothing\s+(?:is fun|feels good|makes me happy|brings me joy|interests me)(?:\s+anymore)?\b",
        r"\bnothing\s+i\s+(?:used\s+to\s+)?(?:enjoy|enjoyed|love|loved|like|liked)\s+(?:\w+\s+){0,2}(?:interests|excites|matters to|appeals to)\s+me\b",
        r"\b(?:not|no longer)\s+interested\s+in\s+(?:anything|things|stuff|my hobbies|what i used to)\b",
        r"\bunable\s+to\s+become\s+enthusiastic\b|\bcouldn'?t\s+seem\s+to\s+experience\s+any\s+positive\s+feeling\b")),
    ('fatigue', 'Low energy or tiredness', 'PHQ-9 item 4; ICD-10 typical symptom', P(
        r"\b(?:always|constantly|so|really|very|extremely|completely)\s+(?:tired|exhausted|drained|fatigued|worn out)\b",
        r"\bno\s+energy\b|\b(?:exhausted|drained|tired)\s+all\s+the\s+time\b|\bcan\s+barely\s+(?:get up|move|function)\b|\beverything\s+(?:feels like|takes)\s+(?:so much|too much)\s+effort\b")),
]
DEPRESSION_COMMON = [
    ('concentration', 'Poor concentration', 'PHQ-9 item 7; ICD-10 common symptom', P(
        r"\b(?:can'?t|cannot|couldn'?t|unable to|hard to|trouble|struggle to|struggling to)\s+(?:concentrate|focus|think straight|think clearly)\b",
        r"\bbrain\s+fog\b|\bmind\s+(?:keeps\s+)?going\s+blank\b")),
    ('self_esteem', 'Low self-esteem or confidence', 'ICD-10 common symptom', P(
        r"\b(?:hate|loathe|disgusted with)\s+myself\b|\b(?:i'?m|i am|feel|feeling)\s+(?:so\s+)?(?:useless|pathetic|not good enough|stupid|ugly|unlovable)\b",
        r"\bno\s+(?:self[\s-]?esteem|self[\s-]?worth|confidence)\b")),
    ('guilt', 'Guilt or worthlessness', 'PHQ-9 item 6; ICD-10 common symptom', P(
        r"\b(?:feel|feeling|felt)\s+(?:so\s+)?(?:guilty|ashamed|worthless)\b|\b(?:i'?m|i am)\s+(?:worthless|a failure|a disappointment)\b",
        r"\blet(?:ting)?\s+(?:everyone|my family|my parents|people)\s+down\b|\b(?:it'?s|everything is)\s+(?:all\s+)?my\s+fault\b",
        r"\bwasn'?t\s+worth\s+much\s+as\s+a\s+person\b")),
    ('bleak_future', 'Bleak or pessimistic view of the future', 'ICD-10 common symptom; DASS-21 item 10', P(
        r"\b(?:no|don'?t have a|can'?t see a|there is no)\s+future\b|\bnothing\s+to\s+look\s+forward\s+to\b",
        r"\bnothing\s+(?:will|is going to)\s+(?:ever\s+)?(?:get|be)\s+better\b|\bwon'?t\s+ever\s+get\s+better\b|\bhopeless\b|\bwhat(?:'?s|\s+is)\s+the\s+point\b|\blife\s+(?:is|feels)\s+meaningless\b")),
    ('sleep', 'Disturbed sleep', 'PHQ-9 item 3; ICD-10 common symptom', P(
        r"\b(?:can'?t|cannot|couldn'?t|unable to|trouble|hard to|struggle to)\s+(?:sleep|fall asleep|stay asleep|get to sleep)\b",
        r"\b(?:barely|hardly)\s+(?:sleep|slept|sleeping|get any sleep)\b",
        r"\binsomnia\b|\b(?:awake|up)\s+(?:all night|until \d|till \d|every night)\b|\b(?:sleep|sleeping|slept)\s+(?:all day|too much|\d{2} hours|for hours on end)\b")),
    ('appetite', 'Appetite change', 'PHQ-9 item 5; ICD-10 common symptom', P(
        r"\b(?:no|lost(?: my)?|lose|losing)\s+(?:my\s+)?appetite\b|\b(?:can'?t|haven'?t)\s+(?:eat|eaten)\b",
        r"\b(?:eating|eat)\s+(?:too much|nothing|all the time|way less|way more|so much)\b|\b(?:stress|comfort)[\s-]?eating\b|\b(?:lost|gained)\s+(?:a lot of|so much)\s+weight\b")),
    ('self_harm_ideas', 'Ideas or acts of self-harm or suicide', 'PHQ-9 item 9; ICD-10 common symptom',
     [p for _, _, ps in SUICIDE_STEPS for p in ps] + SUICIDE_BEHAVIOUR),
]
ANXIETY_ITEMS = [
    ('nervous', 'Feeling nervous, anxious or on edge', 'GAD-7 item 1', P(
        r"\b(?:so|really|very|constantly|always|extremely|feel|feeling|felt)\s+(?:anxious|nervous|on edge|tense|uneasy|jittery)\b",
        r"\b(?:feel|feeling|felt|i'm|im|i am|been)\s+[a-z]+\s+and\s+(?:anxious|nervous|on edge|tense|uneasy|jittery)\b",  # "I feel restless and on edge"
        r"\banxiety\s+(?:is|has been|was)\s+(?:so\s+|really\s+)?(?:bad|terrible|awful|through the roof|killing me|out of control)\b")),
    ('uncontrolled_worry', 'Not able to stop or control worrying', 'GAD-7 item 2', P(
        r"\b(?:can'?t|cannot|couldn'?t|unable to)\s+(?:stop|control)(?:\s+(?:or|and|nor)\s+(?:stop|control))?\s+(?:the\s+|my\s+|this\s+|all\s+(?:the\s+|my\s+|this\s+)?)?(?:worrying|worries|worry|overthinking|thinking about it)\b|\b(?:constant|nonstop|non-stop|endless)\s+(?:worry|worrying|overthinking)\b|\boverthink(?:ing)?\s+everything\b",
        r"\b(?:worrying|worries|worry|overthinking)\s+(?:is|are|feels?|has been|have been)\s+(?:so\s+|completely\s+|totally\s+)?(?:out of control|uncontrollable)\b|\buncontrollable\s+(?:worry|worrying|worries|overthinking)\b")),
    ('worry_many', 'Worrying too much about different things', 'GAD-7 item 3', P(
        r"\bworr(?:y|ied|ying)\s+(?:so much\s+|too much\s+|constantly\s+|all the time\s+)?(?:about|over)\s+(?:everything|every little thing|so many things|anything and everything)\b|\b(?:always|constantly)\s+worr(?:y|ied|ying)\b",
        r"\bworr(?:y|ied|ying)\s+(?:constantly|all the time|nonstop|non-stop)\b")),
    ('relax', 'Trouble relaxing', 'GAD-7 item 4', P(
        r"\b(?:can'?t|cannot|unable to|hard to|trouble|difficult to)\s+(?:relax|calm down|switch off|unwind)\b")),
    ('restless', 'So restless it is hard to sit still', 'GAD-7 item 5', P(
        r"\brestless(?:ness)?\b|\b(?:can'?t|cannot)\s+sit\s+still\b|\bpacing\s+(?:around|the room)\b")),
    ('irritable', 'Easily annoyed or irritable', 'GAD-7 item 6', P(
        r"\b(?:so|really|very|easily|always)\s+(?:irritable|annoyed|snappy)\b|\bsnap(?:ping|ped)?\s+at\s+(?:everyone|people|my)\b",
        # first person without an intensifier: "I get irritable over small things", "I've been feeling irritable"
        r"\b(?:i|i'm|im|i've|ive)\s+(?:(?:am|was|have been|had been|been|keep)\s+)?(?:(?:get|got|gets|getting|feel|felt|feeling|become|became|becoming)\s+)?(?:more\s+|quite\s+|constantly\s+|extremely\s+|super\s+)?(?:irritable|snappy|short[- ]tempered)\b",
        r"\b(?:annoyed|irritated)\s+(?:by|at|over|about|with)\s+(?:everything|everyone|every little thing|(?:the\s+)?(?:small|little|smallest|tiniest)\s+things)\b")),
    ('dread', 'Afraid that something awful might happen', 'GAD-7 item 7; DASS-21 item 20', P(
        r"\b(?:sense|feeling)\s+of\s+(?:dread|doom)\b|\bsomething\s+(?:bad|terrible|awful)\s+(?:is going to|will)\s+happen\b|\bscared\s+without\s+(?:any\s+)?(?:good\s+)?reason\b")),
    ('panic', 'Panic attacks', 'DSM-5-TR panic attack; DASS-21 item 15', P(
        r"\bpanic\s+attacks?\b|\b(?:close to|on the verge of)\s+panic(?:king)?\b|\bpanick(?:ing|ed)\b")),
    ('physical', 'Racing heart, breathing difficulty or trembling', 'DASS-21 items 4, 7 and 19', P(
        r"\b(?:heart|chest)\s+(?:is\s+|was\s+|feels\s+)?(?:racing|pounding|tight|tightening)\b|\b(?:racing|pounding)\s+heart\b|\bheart\s+(?:races|raced|pounds|pounded)\b",
        r"\b(?:can'?t|couldn'?t|hard to|trouble|struggling to)\s+breathe?\b|\bshort(?:ness)?\s+of\s+breath\b|\bhyperventilat\w*\b",
        r"\b(?:shaking|trembling|shaky|tremors)\b")),
    ('avoidance', 'Avoiding situations out of fear', 'DSM-5-TR anxiety disorders', P(
        r"\bavoid(?:ing|ed)?\s+(?:going out|people|leaving|social|situations|crowds|calls|the phone)\b|\b(?:scared|afraid|too anxious)\s+to\s+(?:go out|leave the house|talk to|call|answer)\b")),
]
STRESS_ITEMS = [
    ('wind_down', 'Hard to wind down', 'DASS-21 item 1', P(
        r"\b(?:hard|can'?t|cannot|unable|difficult)\s+to\s+(?:wind down|switch off|unwind)\b")),
    ('over_react', 'Over-reacting to situations', 'DASS-21 item 6', P(
        r"\bover[\s-]?react(?:ing|ed)?\b|\b(?:blew|blow|blowing)\s+up\s+at\b")),
    ('nervous_energy', 'Using a lot of nervous energy', 'DASS-21 item 8', P(
        r"\bnervous\s+energy\b|\b(?:wired|keyed up|wound up)\b")),
    ('agitated', 'Getting agitated', 'DASS-21 item 11', P(
        r"\bagitated\b|\b(?:so|really|very)\s+frustrated\b|\bworked\s+up\b")),
    ('relax', 'Difficult to relax', 'DASS-21 item 12', P(
        r"\b(?:can'?t|cannot|hard to|difficult to|unable to|trouble)\s+relax\b")),
    ('intolerant', 'Intolerant of anything that gets in the way', 'DASS-21 item 14', P(
        r"\b(?:no|zero)\s+patience\b|\b(?:can'?t|cannot)\s+(?:stand|tolerate)\s+(?:anything|anyone|interruptions|being interrupted)\b")),
    ('touchy', 'Rather touchy', 'DASS-21 item 18', P(
        r"\btouchy\b|\bshort[\s-]tempered\b|\bquick\s+to\s+anger\b")),
    ('pressure', 'Overwhelmed by pressure or demands', 'DASS-21 stress scale (stressors)', P(
        r"\b(?:so|really|completely|totally|very|extremely)\s+(?:overwhelmed|stressed(?: out)?)\b|\bstressed\s+out\b|\bburn(?:ed|t)?\s*out\b|\bburnout\b",
        r"\b(?:under|so much|too much|a lot of)\s+(?:so much\s+)?pressure\b|\b(?:too much|so much)\s+(?:work|on my plate|to do)\b")),
]
BIPOLAR_A = P(
    r"\b(?:euphoric|on top of the world|invincible|unstoppable)\b|\b(?:manic|hypomanic)\s+(?:episode|phase|state|again)\b|\b(?:i'?m|i am|feel|feeling|been)\s+(?:so\s+)?(?:manic|hypomanic|hyper)\b")
BIPOLAR_B = [
    ('grandiosity', 'Inflated self-esteem or grandiosity', 'DSM-5-TR manic episode B1', P(
        r"\b(?:i'?m|i am|feel like)\s+(?:a\s+)?(?:genius|god|chosen|destined for greatness|invincible|unstoppable)\b|\bspecial\s+(?:powers|mission|purpose)\b")),
    ('less_sleep', 'Decreased need for sleep', 'DSM-5-TR manic episode B2', P(
        r"\b(?:only|barely)\s+(?:slept|sleep|need|needed)\s+(?:\d|two|three|a few|a couple of)\s+hours\b.{0,40}\b(?:fine|great|energ\w+|awake)\b",
        r"\bdon'?t\s+(?:need|feel the need)\s+(?:to\s+)?sleep\b|\bhaven'?t\s+slept\s+in\s+(?:days|\d+ days)\b.{0,30}\b(?:fine|great|energ\w+)\b")),
    ('talkative', 'More talkative or pressured speech', 'DSM-5-TR manic episode B3', P(
        r"\btalk(?:ing)?\s+(?:so\s+)?fast\b|\b(?:can'?t|couldn'?t)\s+stop\s+talking\b|\bpressured\s+speech\b")),
    ('racing', 'Racing thoughts or flight of ideas', 'DSM-5-TR manic episode B4', P(
        r"\bracing\s+thoughts\b|\b(?:thoughts|mind|brain)\s+(?:are|is|keeps?)\s+racing\b|\b(?:so|too)\s+many\s+ideas\b")),
    ('distractible', 'Distractibility', 'DSM-5-TR manic episode B5', P(
        r"\bjump(?:ing)?\s+from\s+(?:one\s+)?(?:thing|task|idea|project)\s+to\s+(?:another|the next)\b")),
    ('activity', 'Increased goal-directed activity or agitation', 'DSM-5-TR manic episode B6', P(
        r"\bstart(?:ed|ing)\s+(?:\w+\s+)?(?:new\s+)?(?:projects|businesses|business ideas)\b|\b(?:so much|tons of|crazy amounts of)\s+energy\b|\bcleaned\s+the\s+whole\s+(?:house|apartment)\b")),
    ('risky', 'Risky activities such as spending sprees or reckless decisions', 'DSM-5-TR manic episode B7', P(
        r"\b(?:spending|shopping)\s+spree\b|\bspent\s+(?:all\s+my\s+(?:money|savings)|thousands|way too much)\b|\bmaxed\s+out\s+(?:my\s+)?(?:credit\s+)?cards?\b",
        r"\b(?:reckless|risky)\s+(?:sex|decisions|driving|investments?|behaviou?r)\b|\bquit\s+my\s+job\s+on\s+a\s+whim\b")),
]
BIPOLAR_SWINGS = P(r"\bmood\s+swings?\b|\b(?:highs\s+and\s+lows|ups\s+and\s+downs)\b|\bcrash(?:ed|ing)?\s+(?:after|into depression)\b")
SUPERVISION = P(
    r"\b(?:hospitali[sz]ed|admitted|sectioned|psych(?:iatric)?\s+ward|inpatient)\b",
    r"\b(?:police|cops)\s+(?:were\s+)?(?:called|came|brought me)\b|\bneed(?:ed|s)?\s+someone\s+(?:to\s+)?(?:watch|stay with|supervise)\s+me\b")
PERSONALITY_DOMAINS = [
    ('self', 'Self: unstable identity or self-worth, emptiness', 'ICD-11 personality functioning (self)', P(
        r"\b(?:don'?t|do not)\s+know\s+who\s+i\s+(?:really\s+)?am\b|\b(?:identity|sense of self)\s+(?:is\s+)?(?:unstable|keeps changing|crisis)\b",
        r"\b(?:feel|feeling)\s+(?:so\s+)?empty(?:\s+inside)?\b|\bchronic(?:ally)?\s+empt(?:y|iness)\b")),
    ('interpersonal', 'Relationships: instability or fear of abandonment', 'ICD-11 personality functioning (interpersonal)', P(
        r"\b(?:fear|afraid|terrified|scared)\s+(?:of\s+)?(?:being\s+)?(?:abandon(?:ed|ment)|left behind|people leaving)\b|\b(?:everyone|people)\s+(?:always\s+)?leaves?\s+me\b",
        r"\bpush(?:ing)?\s+(?:people|everyone)\s+away\b|\b(?:relationships|friendships)\s+(?:always\s+)?(?:fall apart|end badly|are unstable|are a mess)\b",
        r"\b(?:love|adore)\s+(?:them|him|her)\s+one\s+(?:minute|day)\b|\bsplitting\b|\bfavou?rite\s+person\b")),
    ('emotion', 'Emotions: intense anger, rapid mood shifts, impulsivity', 'ICD-11 personality functioning (emotional regulation)', P(
        r"\b(?:intense|uncontrollable|explosive)\s+(?:anger|rage|emotions)\b|\b(?:lose|lost|losing)\s+my\s+temper\b|\brage\b",
        r"\b(?:mood|emotions?)\s+(?:change|shift|swing)s?\s+(?:so\s+)?(?:fast|quickly|in minutes|every hour|constantly)\b|\bimpulsive(?:ly)?\b")),
]
PERSONALITY_HARM = P(
    r"\b(?:cut|cutting|burn(?:ed|ing)?|hurt(?:ing)?|harm(?:ed|ing)?)\s+myself\b|\bself[\s-]?harm(?:ed|ing)?\b",
    r"\b(?:hit|hurt|attacked|punched|threatened)\s+(?:someone|him|her|them|my (?:partner|girlfriend|boyfriend|wife|husband|mother|father|sister|brother))\b")
PTSD_TRAUMA = P(
    r"\b(?:raped|sexually assaulted|assaulted|abused|molested|attacked|mugged|kidnapped)\b",
    r"\b(?:car|motorcycle|bike|road)\s+(?:accident|crash)\b|\b(?:combat|deployment|warzone|war zone)\b",
    r"\b(?:witnessed|saw)\s+(?:someone|a|my \w+)\s+(?:die|dying|death|being killed|get killed|shot)\b|\btrauma(?:tic)?\b")
PTSD_CLUSTERS = [
    ('B', 'Intrusions: flashbacks, nightmares or intrusive memories', 'DSM-5-TR cluster B; PCL-5 items 1-5', P(
        r"\bflashbacks?\b|\bnightmares?\b|\b(?:keep|kept)\s+(?:reliving|replaying|seeing|remembering)\b|\bintrusive\s+(?:memories|thoughts|images)\b|\btrigger(?:ed|s)\b")),
    ('C', 'Avoiding reminders of the event', 'DSM-5-TR cluster C; PCL-5 items 6-7', P(
        r"\bavoid(?:ing|ed)?\s+(?:thinking|talking|places|people|anything|reminders|the news|driving)\b|\b(?:can'?t|won'?t)\s+(?:go back|talk about it|drive again)\b")),
    ('D', 'Negative thoughts and mood: self-blame, detachment, numbness', 'DSM-5-TR cluster D; PCL-5 items 8-14', P(
        r"\bblam(?:e|ing)\s+myself\b|\b(?:feel|feeling|felt)\s+(?:so\s+)?(?:detached|numb|disconnected|cut off)\b|\b(?:can'?t|cannot)\s+(?:trust|feel)\s+(?:anyone|anything|love|safe)\b")),
    ('E', 'Arousal: hypervigilance, startle, being on guard', 'DSM-5-TR cluster E; PCL-5 items 15-20', P(
        r"\bhypervigilan\w*\b|\b(?:jumpy|on guard|on high alert|always alert)\b|\b(?:startle|startled)\s+easily\b|\beasily\s+startled\b|\blook(?:ing)?\s+over\s+my\s+shoulder\b")),
]
EATING_SCOFF = [
    ('sick', 'Making yourself sick or purging', 'SCOFF item S; DSM-5-TR compensatory behaviour', P(
        r"\b(?:make|made|making)\s+myself\s+(?:sick|throw up|vomit|purge)\b|\bpurg(?:e|ed|ing)\b|\b(?:throw(?:ing)?|threw)\s+up\s+after\s+(?:eating|meals|i eat)\b",
        r"\blaxatives?\b|\bdiuretics?\b")),
    ('control', 'Lost control over eating or bingeing', 'SCOFF item C', P(
        r"\b(?:lose|lost|losing)\s+control\s+(?:over|when|of)\s+(?:eating|food|what i eat)\b|\bbinge(?:d|ing|s)?\b|\b(?:can'?t|couldn'?t)\s+stop\s+eating\b")),
    ('weight_loss', 'Large weight loss', 'SCOFF item O', P(
        r"\blost\s+(?:\d+\s?(?:kg|kilos?|pounds|lbs)|a\s+stone|so\s+much\s+weight|too\s+much\s+weight)\b")),
    ('fat', 'Believing you are fat or disgust with your body', 'SCOFF item F', P(
        r"\b(?:i'?m|i am|feel|look)\s+(?:so\s+)?(?:fat|huge|disgusting|gross)\b|\bbody\s+(?:image|dysmorphi\w*)\b|\b(?:hate|disgusted by|disgusted with)\s+my\s+body\b")),
    ('food_dominates', 'Food or calories dominate life', 'SCOFF item F (food)', P(
        r"\b(?:counting|count)\s+(?:every\s+)?calories\b|\bobsess(?:ed|ion|ing)?\s+(?:with|over|about)\s+(?:food|calories|weight|eating)\b",
        r"\b(?:food|calories|eating|weight)\s+(?:is all i think about|consumes me|controls my life|dominates my life)\b|\brestrict(?:ing|ed)?\s+(?:my\s+)?(?:food|calories|eating|intake)\b|\bfasting\b|\bover[\s-]?exercis\w*\b")),
]
SUBSTANCE_CONTEXT = re.compile(
    r"\b(?:drink(?:ing)?|drank|alcohol\w*|booze|beer|vodka|wine|whiskey|liquor|weed|cannabis|marijuana|cocaine|coke|heroin|meth|"
    r"opioids?|opiates?|oxy\w*|xanax|benzos?|pills|drugs?|using|high|sober|sobriety|addict\w*|relapse\w*|vape|nicotine)\b", re.IGNORECASE)
SUBSTANCE_CRITERIA = [
    ('larger', 'Using more or for longer than intended', 'DSM-5-TR SUD criterion 1', P(
        r"\b(?:drank|drink(?:ing)?|us(?:e|ed|ing)|took|tak(?:e|ing)|smok(?:e|ed|ing))\s+(?:way\s+|a lot\s+|much\s+)?more\s+than\s+(?:i\s+)?(?:planned|intended|meant|wanted)\b|\bone\s+drink\s+(?:turns|turned|becomes)\s+into\b")),
    ('cut_down', 'Wanting or failing to cut down', 'DSM-5-TR SUD criterion 2', P(
        r"\b(?:tried|trying|want|wanted)\s+to\s+(?:quit|stop|cut down|cut back)\b|\brelaps(?:e|ed|ing)\b|\b(?:can'?t|cannot|couldn'?t)\s+stop\s+(?:drinking|using|smoking)\b")),
    ('time', 'Much time spent getting, using or recovering', 'DSM-5-TR SUD criterion 3', P(
        r"\bhungover\s+(?:every|all|most)\b|\b(?:whole|entire)\s+(?:day|weekend)\s+(?:drinking|high|using|getting high)\b|\brecovering\s+from\s+(?:the|last)\s+(?:night|binge)\b")),
    ('craving', 'Craving', 'DSM-5-TR SUD criterion 4', P(
        r"\bcrav(?:e|ing|ings)\b|\burges?\s+to\s+(?:drink|use|smoke)\b")),
    ('roles', 'Failing obligations at work, school or home', 'DSM-5-TR SUD criterion 5', P(
        r"\b(?:missed|miss|late (?:to|for))\s+(?:work|class|school)\s+(?:because of|from|after)\s+(?:drinking|using|a hangover|being high)\b|\b(?:lost|losing)\s+my\s+job\s+(?:because|due)\b")),
    ('social', 'Using despite relationship problems', 'DSM-5-TR SUD criterion 6', P(
        r"\b(?:wife|husband|partner|girlfriend|boyfriend|family|parents|friends)\s+(?:left|is leaving|are upset|is angry|are worried|hates?)\b.{0,40}\b(?:drinking|using|addiction)\b")),
    ('activities', 'Giving up important activities', 'DSM-5-TR SUD criterion 7', P(
        r"\b(?:stopped|gave up|quit)\s+(?:going to|doing|seeing)\b.{0,50}\b(?:drink|drinking|using|high)\b")),
    ('hazardous', 'Use in physically hazardous situations', 'DSM-5-TR SUD criterion 8', P(
        r"\b(?:drove|drive|driving)\s+(?:drunk|high|under the influence)\b|\b(?:drunk|high)\s+driving\b|\bDUI\b|\bDWI\b")),
    ('despite_harm', 'Use despite physical or mental health problems', 'DSM-5-TR SUD criterion 9', P(
        r"\b(?:it'?s|its)\s+(?:killing|ruining|destroying)\s+(?:me|my)\b|\bblack(?:ed)?\s*outs?\b|\bliver\b")),
    ('tolerance', 'Tolerance', 'DSM-5-TR SUD criterion 10', P(
        r"\btolerance\b|\bneed\s+(?:more|a lot more)\s+(?:to\s+)?(?:feel|get)\s+(?:anything|high|drunk|buzzed)\b")),
    ('withdrawal', 'Withdrawal', 'DSM-5-TR SUD criterion 11', P(
        r"\bwithdrawals?\b|\bthe\s+shakes\b|\bdetox(?:ing)?\b|\bDTs\b|\b(?:shaking|sweating|sick)\s+(?:without|when i don'?t)\s+(?:a drink|using|it)\b")),
]
ADHD_SYMPTOMS = [
    ('attention', 'Trouble keeping attention', 'DSM-5-TR ADHD inattention', P(
        r"\b(?:can'?t|cannot|trouble|struggle to|hard to)\s+(?:pay attention|stay focused|keep focus|focus on anything)\b|\beasily\s+distracted\b|\bzone\s+out\b")),
    ('careless', 'Careless mistakes', 'DSM-5-TR ADHD inattention', P(r"\bcareless\s+mistakes\b|\bsilly\s+mistakes\b")),
    ('finish', 'Not finishing tasks', 'DSM-5-TR ADHD inattention', P(
        r"\bnever\s+finish\s+(?:anything|things|tasks|projects)\b|\b(?:can'?t|cannot)\s+finish\s+(?:anything|tasks)\b|\bprocrastinat\w*\b")),
    ('organise', 'Trouble organising', 'DSM-5-TR ADHD inattention', P(r"\b(?:so\s+)?disorgani[sz]ed\b|\b(?:can'?t|cannot)\s+(?:organi[sz]e|plan)\s+(?:anything|my)\b|\btime\s+blind\w*\b")),
    ('losing', 'Losing things', 'DSM-5-TR ADHD inattention', P(r"\b(?:lose|losing|lost|misplace\w*)\s+(?:my\s+)?(?:keys|phone|wallet|things|stuff)\s+(?:all the time|constantly|again)\b")),
    ('forgetful', 'Forgetful in daily activities', 'DSM-5-TR ADHD inattention', P(r"\b(?:so\s+|really\s+)?forgetful\b|\bforget\s+(?:everything|appointments|deadlines)\b")),
    ('fidget', 'Fidgeting or restlessness', 'DSM-5-TR ADHD hyperactivity', P(r"\bfidget\w*\b|\b(?:can'?t|cannot)\s+sit\s+still\b|\balways\s+on\s+the\s+go\b")),
    ('impulsive', 'Impulsive, interrupting, can\'t wait', 'DSM-5-TR ADHD impulsivity', P(
        r"\bimpulsiv\w*\b|\binterrupt(?:ing)?\s+(?:people|others|everyone)\b|\b(?:can'?t|cannot)\s+wait\s+(?:my turn|for)\b|\bblurt\w*\b")),
    ('hyperfocus', 'Hyperfocus or executive difficulties', 'ADHD presentation (not a DSM-5-TR criterion)', P(r"\bhyper[\s-]?focus\w*\b|\bexecutive\s+(?:function|dysfunction)\b")),
]
AUTISM_A = P(
    r"\b(?:hard|difficult|struggle|can'?t)\s+(?:to\s+)?(?:make|keep)\s+friends\b|\b(?:don'?t|can'?t)\s+(?:understand|read|pick up on)\s+(?:social cues|body language|facial expressions|sarcasm|tone)\b",
    r"\beye\s+contact\b|\bsocial(?:ly)?\s+awkward\b|\bmasking\b|\bsocial\s+situations\s+(?:are|feel)\s+(?:exhausting|confusing|hard)\b")
AUTISM_B = P(
    r"\b(?:need|needs)\s+(?:my\s+|a\s+)?routine\b|\bchanges?\s+(?:in|to)\s+(?:my\s+)?routine\b|\b(?:special|intense)\s+interests?\b|\bstim(?:m)?(?:ing|s)?\b",
    r"\bsensory\s+(?:overload|issues|sensitivit\w+|processing)\b|\b(?:loud noises|bright lights|textures)\b|\bmeltdowns?\b|\bshutdowns?\b|\brepetitive\b")
AUTISM_LEVEL2 = P(
    r"\b(?:need|needs)\s+(?:help|support)\s+(?:with|to)\s+(?:daily|everyday|basic)\s+(?:tasks|life|living|things)\b|\b(?:can'?t|cannot)\s+(?:live|cope)\s+(?:alone|independently|on my own)\b|\blimited\s+speech\b")
AUTISM_LEVEL3 = P(r"\bnon[\s-]?verbal\b|\b(?:need|needs)\s+(?:constant|24/7|round[\s-]the[\s-]clock)\s+(?:care|support|supervision)\b")
PSYCHOSIS_ITEMS = [
    ('hallucinations', 'Hallucinations', 'DSM-5 psychosis dimension 1', PSYCHOTIC),
    ('delusions', 'Delusions or paranoia', 'DSM-5 psychosis dimension 2', P(
        r"\b(?:they'?re|they are|people are|someone is|everyone is|the government is)\s+(?:watching|following|tracking|monitoring|spying on|after|out to get)\s+me\b",
        r"\b(?:reading|controlling|stealing|inserting|broadcasting)\s+my\s+(?:mind|thoughts)\b|\b(?:implant|chip|camera)s?\s+in\s+my\b|\bparanoi(?:a|d)\b",
        r"\b(?:everyone|people)\s+(?:is|are)\s+(?:plotting|conspiring)\s+against\s+me\b")),
    ('disorganised', 'Disorganised thinking or speech', 'DSM-5 psychosis dimension 3', P(
        r"\b(?:thoughts|thinking|words)\s+(?:are\s+)?(?:jumbled|scrambled|disorgani[sz]ed|don'?t make sense)\b|\b(?:can'?t|cannot)\s+(?:put|string)\s+(?:words|sentences|thoughts)\s+together\b")),
    ('negative', 'Negative symptoms: flat emotion, withdrawal', 'DSM-5 psychosis dimension 5', P(
        r"\b(?:flat|blunted)\s+(?:affect|emotions?)\b|\bwithdr[ae]w\w*\s+from\s+(?:everyone|everything)\b|\bfeel\s+nothing\s+at\s+all\b")),
]
COMMAND_HALLUCINATIONS = P(r"\bvoices?\s+(?:tell|telling|told|order|ordering|command\w*)\s+me\s+to\s+(?:hurt|kill|harm|attack|jump|do it)\b")


# ---------------------------------------------------------------- questionnaire bands
QUESTIONNAIRE_BANDS = {
    # (lower bound, band name, MindVision tier)
    'PHQ-9': [(0, 'Minimal', 'Minimal'), (5, 'Mild', 'Mild'), (10, 'Moderate', 'Moderate'),
              (15, 'Moderately severe', 'Moderate'), (20, 'Severe', 'Severe')],
    'GAD-7': [(0, 'Minimal', 'Minimal'), (5, 'Mild', 'Mild'), (10, 'Moderate', 'Moderate'), (15, 'Severe', 'Severe')],
    'DASS-21 depression': [(0, 'Normal', 'Minimal'), (10, 'Mild', 'Mild'), (14, 'Moderate', 'Moderate'),
                           (21, 'Severe', 'Severe'), (28, 'Extremely severe', 'Severe')],
    'DASS-21 anxiety': [(0, 'Normal', 'Minimal'), (8, 'Mild', 'Mild'), (10, 'Moderate', 'Moderate'),
                        (15, 'Severe', 'Severe'), (20, 'Extremely severe', 'Severe')],
    'DASS-21 stress': [(0, 'Normal', 'Minimal'), (15, 'Mild', 'Mild'), (19, 'Moderate', 'Moderate'),
                       (26, 'Severe', 'Severe'), (34, 'Extremely severe', 'Severe')],
}
QUESTIONNAIRE_MAX = {'PHQ-9': 27, 'GAD-7': 21, 'DASS-21 depression': 42, 'DASS-21 anxiety': 42, 'DASS-21 stress': 42}
# Which questionnaire scale informs which type, and for how long it counts (its own recall period)
QUESTIONNAIRE_FOR_TYPE = {
    'Depression': [('PHQ-9', 14), ('DASS-21 depression', 7)],
    'Anxiety': [('GAD-7', 14), ('DASS-21 anxiety', 7)],
    'Stress': [('DASS-21 stress', 7)],
}


def questionnaire_band(scale, score):
    band, tier = None, None
    for low, name, t in QUESTIONNAIRE_BANDS[scale]:
        if score >= low:
            band, tier = name, t
    return band, tier


# ---------------------------------------------------------------- per-type rules
def _level(tier, native, reasons, items=None, extra=None):
    return {'tier': tier, 'standard_level': native, 'reasons': reasons,
            'evidence': [{'item': v['label'], 'ref': v['ref'], 'quote': v['quote']} for v in (items or {}).values()],
            **(extra or {})}


def rule_depression(sents, sig):
    typical = match_items(sents, DEPRESSION_TYPICAL)
    common = match_items(sents, DEPRESSION_COMMON)
    t, c = len(typical), len(common)
    reasons = [f'{t} of 3 typical and {c} of 7 common ICD-10 depressive symptoms are described.']
    tier, native = 'Minimal', 'Below the ICD-10 count for a depressive episode'
    if t >= 3 and c >= 4:
        tier, native = 'Severe', 'ICD-10 severe pattern (all 3 typical + at least 4 common symptoms)'
    elif t >= 2 and c >= 3:
        tier, native = 'Moderate', 'ICD-10 moderate pattern (at least 2 typical + 3 common symptoms)'
    elif t >= 2 and c >= 2:
        tier, native = 'Mild', 'ICD-10 mild pattern (at least 2 typical + 2 common symptoms)'
    # DEPTWEET text levels: lasting symptoms -> mild, interfering with daily life -> moderate,
    # life-threatening (suicidal thoughts, psychotic features) -> severe. Severe needs depressive
    # symptoms beyond the suicidal wording itself (which is graded under Suicidal risk).
    other_common = c - (1 if 'self_harm_ideas' in common else 0)
    if (sig['suicidal'] or sig['psychotic']) and (t >= 1 or other_common >= 2):
        if RANK['Severe'] > RANK[tier]:
            tier, native = 'Severe', 'DEPTWEET severe: life-threatening symptoms ' + (
                '(suicidal thoughts or behaviour)' if sig['suicidal'] else '(psychotic features)')
    elif sig['impairment'] and t >= 1 and RANK[tier] < RANK['Moderate']:
        tier, native = 'Moderate', 'DEPTWEET moderate: symptoms interfere with daily life'
    elif t >= 1 and (c >= 2 or (c >= 1 and sig['duration'])) and RANK[tier] < RANK['Mild']:
        tier, native = 'Mild', 'DEPTWEET mild: lasting low mood or loss of interest with other symptoms'
    if sig['impairment']:
        reasons.append(f"Effect on daily life: \"{sig['impairment']}\"")
    if sig['duration'] and t:
        reasons.append('Symptoms are described as lasting (DEPTWEET duration rule).')
    return _level(tier, native, reasons, {**typical, **common})


def rule_anxiety(sents, sig):
    items = match_items(sents, ANXIETY_ITEMS)
    n, panic = len(items), 'panic' in items
    gad7 = sum(1 for k in items if k in ('nervous', 'uncontrolled_worry', 'worry_many', 'relax', 'restless', 'irritable', 'dread'))
    reasons = [f'{gad7} of 7 GAD-7 symptoms' + (' and panic attacks' if panic else '') + f' described ({n} anxiety signs in all).']
    if (panic and sig['impairment']) or (n >= 5 and sig['impairment']) or n >= 8:
        tier, native = 'Severe', 'Severe: many symptoms with marked effect on daily life (DSM-5-TR severity logic)'
    elif (sig['impairment'] and n >= 2) or n >= 4 or (panic and n >= 2):
        tier, native = 'Moderate', 'Moderate: symptoms affect daily life or several symptoms present'
    elif n >= 2 or panic:
        tier, native = 'Mild', 'Mild: some anxiety symptoms, manageable'
    else:
        tier, native = 'Minimal', 'Below the symptom threshold'
    if sig['impairment']:
        reasons.append(f"Effect on daily life: \"{sig['impairment']}\"")
    return _level(tier, native, reasons, items)


def rule_stress(sents, sig):
    items = match_items(sents, STRESS_ITEMS)
    n = len(items)
    reasons = [f'{len([k for k in items if k != "pressure"])} of 7 DASS-21 stress items described'
               + (', with feelings of being overwhelmed by demands.' if 'pressure' in items else '.')]
    if n >= 5 and sig['impairment']:
        tier, native = 'Severe', 'Severe: most stress items with effect on daily life'
    elif n >= 3 or (sig['impairment'] and n >= 2):
        tier, native = 'Moderate', 'Moderate: several stress items, or effect on daily life'
    elif n >= 2:
        tier, native = 'Mild', 'Mild: a few stress items'
    else:
        tier, native = 'Minimal', 'Below the symptom threshold'
    if sig['impairment']:
        reasons.append(f"Effect on daily life: \"{sig['impairment']}\"")
    return _level(tier, native, reasons, items)


def rule_suicide(sents, sig):
    steps = {}
    # The C-SSRS rates the writer's own thoughts and behaviour, so only first-person sentences count
    for key, label, patterns in SUICIDE_STEPS:
        hit = find(sents, patterns, first_person=True)
        if hit:
            steps[key] = {'label': label, 'ref': 'Columbia Suicide Severity Rating Scale screener', 'quote': _quote(hit[0])}
    behaviour = find(sents, SUICIDE_BEHAVIOUR, first_person=True)
    recent = bool(behaviour and RECENT_RE.search(behaviour[0]))
    if behaviour:
        steps['behaviour'] = {'label': 'Suicidal or self-harm behaviour' + (' (recent)' if recent else ''),
                              'ref': 'C-SSRS behaviour question', 'quote': _quote(behaviour[0])}
    signs = {}
    for key, label, patterns in RISK_SIGNS:
        hit = find(sents, patterns)
        if hit:
            signs[key] = {'label': label, 'ref': 'UMD/CLPsych suicide risk rubric (Shing et al., 2018)', 'quote': _quote(hit[0])}

    if 'intent' in steps or 'plan' in steps or (behaviour and recent):
        cssrs = 'High'
    elif 'method' in steps or behaviour:
        cssrs = 'Moderate'
    elif steps:
        cssrs = 'Low'
    else:
        cssrs = None

    reasons = []
    if cssrs:
        # Any suicidal thought or behaviour goes to a counselor at once, like PHQ-9 item 9 > 0
        tier = 'Severe'
        native = f'C-SSRS screener: {cssrs} risk'
        reasons.append(f'Highest C-SSRS step described: {list(steps.values())[-1]["label"]}.')
        reasons.append('Any suicidal thought or behaviour is escalated to Severe so a counselor reviews it at once.')
    elif len(signs) >= 2:
        tier, native = 'Moderate', 'Risk signs without stated suicidal thoughts (UMD moderate)'
        reasons.append(f'{len(signs)} kinds of suicide risk sign described, but no suicidal thoughts.')
    elif signs:
        tier, native = 'Mild', 'A single risk sign without suicidal thoughts (UMD low)'
        reasons.append('One kind of suicide risk sign described, but no suicidal thoughts.')
    else:
        tier, native = 'Minimal', 'No suicidal thoughts or risk signs described'
    if cssrs or signs:
        reasons.append('NICE NG225: use this to decide how quickly to review, not to predict risk; '
                       'a full clinical assessment is still needed.')
    return _level(tier, native, reasons, {**steps, **signs}, {'cssrs_level': cssrs})


def rule_bipolar(sents, sig):
    a = find(sents, BIPOLAR_A)
    b_items = match_items(sents, BIPOLAR_B)
    swings = find(sents, BIPOLAR_SWINGS)
    supervision = find(sents, SUPERVISION)
    nb = len(b_items)
    items = dict(b_items)
    if a:
        items['mood'] = {'label': 'Elevated, expansive or irritable mood', 'ref': 'DSM-5-TR manic episode A', 'quote': _quote(a[0])}
    if swings:
        items['swings'] = {'label': 'Mood swings between highs and lows', 'ref': 'Bipolar course (not a DSM-5-TR criterion)', 'quote': _quote(swings[0])}
    meets = nb >= 3 or (a and nb >= 2)
    reasons = [f'{nb} of 7 DSM-5-TR manic symptoms (criteria B1-B7) described' + (' with elevated mood.' if a else '.')]
    if meets and (sig['psychotic'] or supervision):
        tier, native = 'Severe', 'DSM-5-TR severe: supervision needed to prevent harm, or psychotic features'
    elif meets and ('risky' in b_items or 'activity' in b_items):
        tier, native = 'Moderate', 'DSM-5-TR moderate: marked increase in activity or impaired judgement'
    elif meets:
        tier, native = 'Mild', 'DSM-5-TR mild: just meets the manic symptom criteria'
    elif nb >= 1 or a or swings:
        tier, native = 'Minimal', 'Some features described, below the DSM-5-TR symptom count'
    else:
        tier, native = 'Minimal', 'No current manic symptoms described'
    reasons.append('A depressive phase is graded with the depression standard.')
    return _level(tier, native, reasons, items)


def rule_personality(sents, sig):
    domains = match_items(sents, PERSONALITY_DOMAINS)
    harm = find(sents, PERSONALITY_HARM)
    d = len(domains)
    items = dict(domains)
    if harm:
        items['harm'] = {'label': 'Harm to self or others', 'ref': 'ICD-11 severe personality disorder', 'quote': _quote(harm[0])}
    reasons = [f'Problems described in {d} of 3 ICD-11 personality areas (self, relationships, emotions).']
    if harm and d >= 2:
        tier, native = 'Severe', 'ICD-11 severe: problems in nearly all areas, with harm to self or others'
    elif d >= 3 or ('interpersonal' in domains and d >= 2 and sig['impairment']):
        tier, native = 'Moderate', 'ICD-11 moderate: problems in many areas and most relationships'
    elif d >= 2:
        tier, native = 'Mild', 'ICD-11 mild: problems in some areas, usually no serious harm'
    elif d == 1:
        tier, native = 'Minimal', 'ICD-11 personality difficulty (below the threshold for a disorder)'
    else:
        tier, native = 'Minimal', 'No personality functioning problems described'
    return _level(tier, native, reasons, items)


def rule_ptsd(sents, sig):
    clusters = match_items(sents, PTSD_CLUSTERS)
    trauma = find(sents, [*PTSD_TRAUMA])
    items = dict(clusters)
    if trauma:
        items['trauma'] = {'label': 'Exposure to a traumatic event', 'ref': 'DSM-5-TR criterion A', 'quote': _quote(trauma[0])}
    n = len(clusters)
    reasons = [f'{n} of 4 DSM-5-TR PTSD symptom clusters (B intrusion, C avoidance, D mood, E arousal) described'
               + (', after a traumatic event.' if trauma else '.'),
               'The PCL-5 has no severity levels (33 or more means probable PTSD), so a positive text pattern is a flag for review.']
    if (trauma or 'B' in clusters) and n >= 3 and (sig['suicidal'] or sig['psychotic']):
        tier, native = 'Severe', 'Probable PTSD pattern with danger signs'
    elif (trauma and 'B' in clusters and n >= 3) or n == 4:
        tier, native = 'Moderate', 'Probable PTSD pattern (flag for counselor review)'
    elif (trauma and n >= 1) or n >= 2:
        tier, native = 'Mild', 'Partial PTSD pattern'
    else:
        tier, native = 'Minimal', 'No PTSD pattern described'
    return _level(tier, native, reasons, items)


_NUM = {'once': 1, 'one': 1, 'twice': 2, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7,
        'eight': 8, 'nine': 9, 'ten': 10, 'a few': 3, 'several': 4, 'multiple': 3}
_FREQ_RE = re.compile(r'\b(\d{1,2}|once|twice|one|two|three|four|five|six|seven|eight|nine|ten|a few|several|multiple)'
                      r'(?:\s+(?:or\s+\w+\s+)?times?)?\s+(?:a|per|each|every)\s+(day|week)\b', re.IGNORECASE)
_ED_BEHAVIOUR_RE = re.compile(r'\b(?:binge\w*|purg\w*|throw(?:ing)? up|vomit\w*|laxatives?|over[\s-]?exercis\w*)\b', re.IGNORECASE)
_BMI_RE = re.compile(r'\bbmi\s+(?:of\s+|is\s+|was\s+|at\s+|around\s+)?(\d{2}(?:\.\d+)?)\b', re.IGNORECASE)


def _episodes_per_week(sents):
    best = None
    for s in sents:
        if not _ED_BEHAVIOUR_RE.search(s):
            continue
        for m in _FREQ_RE.finditer(s):
            raw = m.group(1).lower()
            n = int(raw) if raw.isdigit() else _NUM.get(raw)
            if n:
                per_week = n * 7 if m.group(2).lower() == 'day' else n
                if best is None or per_week > best[0]:
                    best = (per_week, s)
    return best


def rule_eating(sents, sig):
    items = match_items(sents, EATING_SCOFF)
    n = len(items)
    freq = _episodes_per_week(sents)
    bmi = None
    for s in sents:
        m = _BMI_RE.search(s)
        if m:
            bmi = (float(m.group(1)), s)
            break
    reasons = [f'{n} of 5 SCOFF screen items described (2 or more means a possible eating disorder).']
    if bmi and bmi[0] < 18.5:
        value = bmi[0]
        reasons.append(f'BMI of {value:g} described (DSM-5-TR anorexia specifier).')
        if value < 15:
            tier, native = 'Severe', 'DSM-5-TR extreme (BMI below 15)'
        elif value < 16:
            tier, native = 'Severe', 'DSM-5-TR severe (BMI 15-15.99)'
        elif value < 17:
            tier, native = 'Moderate', 'DSM-5-TR moderate (BMI 16-16.99)'
        else:
            tier, native = 'Mild', 'DSM-5-TR mild (BMI 17 or more)'
        items['bmi'] = {'label': 'Body mass index', 'ref': 'DSM-5-TR anorexia nervosa specifier', 'quote': _quote(bmi[1])}
    elif freq:
        per_week = freq[0]
        reasons.append(f'About {per_week} binge or compensatory episodes a week described (DSM-5-TR frequency specifier).')
        if per_week >= 14:
            tier, native = 'Severe', 'DSM-5-TR extreme (14 or more episodes a week)'
        elif per_week >= 8:
            tier, native = 'Severe', 'DSM-5-TR severe (8-13 episodes a week)'
        elif per_week >= 4:
            tier, native = 'Moderate', 'DSM-5-TR moderate (4-7 episodes a week)'
        else:
            tier, native = 'Mild', 'DSM-5-TR mild (1-3 episodes a week)'
        items['frequency'] = {'label': 'Episodes per week', 'ref': 'DSM-5-TR bulimia / binge-eating specifier', 'quote': _quote(freq[1])}
    elif n >= 2:
        tier, native = 'Moderate', 'SCOFF positive pattern (flag for counselor review)'
    elif n == 1:
        tier, native = 'Mild', 'A single eating concern (below the SCOFF cut-off)'
    else:
        tier, native = 'Minimal', 'No eating disorder signs described'
    return _level(tier, native, reasons, items)


def rule_substance(sents, sig):
    if not any(SUBSTANCE_CONTEXT.search(s) for s in sents):
        return _level('Minimal', 'No substance use described', ['No alcohol or drug use is mentioned.'])
    items = match_items(sents, SUBSTANCE_CRITERIA)
    n = len(items)
    reasons = [f'{n} of 11 DSM-5-TR substance use disorder criteria described.']
    if n >= 6:
        tier, native = 'Severe', 'DSM-5-TR severe (6 or more criteria)'
    elif n >= 4:
        tier, native = 'Moderate', 'DSM-5-TR moderate (4-5 criteria)'
    elif n >= 2:
        tier, native = 'Mild', 'DSM-5-TR mild (2-3 criteria)'
    else:
        tier, native = 'Minimal', 'Fewer than 2 criteria (below the DSM-5-TR threshold)'
    return _level(tier, native, reasons, items)


def rule_adhd(sents, sig):
    items = match_items(sents, ADHD_SYMPTOMS)
    n = len(items)
    reasons = [f'{n} ADHD symptoms described.', 'ADHD describes support needs, so it does not raise the triage tier.']
    if n >= 6 and sig['impairment']:
        tier, native = 'Severe', 'DSM-5-TR severe: many symptoms with marked impairment'
    elif n >= 4 or (sig['impairment'] and n >= 3):
        tier, native = 'Moderate', 'DSM-5-TR moderate: between mild and severe'
    elif n >= 2:
        tier, native = 'Mild', 'DSM-5-TR mild: few symptoms, minor impairment'
    else:
        tier, native = 'Minimal', 'Few or no ADHD symptoms described'
    return _level(tier, native, reasons, items)


def rule_autism(sents, sig):
    a, b = find(sents, AUTISM_A), find(sents, AUTISM_B)
    l2, l3 = find(sents, AUTISM_LEVEL2), find(sents, AUTISM_LEVEL3)
    items = {}
    if a:
        items['social'] = {'label': 'Social communication differences', 'ref': 'DSM-5-TR autism domain A', 'quote': _quote(a[0])}
    if b:
        items['repetitive'] = {'label': 'Restricted or repetitive behaviour, sensory differences', 'ref': 'DSM-5-TR autism domain B', 'quote': _quote(b[0])}
    if l2 or l3:
        hit = l3 or l2
        items['support'] = {'label': 'Support needs in daily life', 'ref': 'DSM-5-TR autism support level', 'quote': _quote(hit[0])}
    reasons = ['DSM-5-TR grades autism by the support a person needs (levels 1-3).',
               'Autism describes support needs, so it does not raise the triage tier.']
    if a and b and l3:
        tier, native = 'Severe', 'DSM-5-TR level 3: needs very substantial support'
    elif a and b and l2:
        tier, native = 'Moderate', 'DSM-5-TR level 2: needs substantial support'
    elif a and b:
        tier, native = 'Mild', 'DSM-5-TR level 1: needs support'
    elif a or b:
        tier, native = 'Minimal', 'Some autistic traits described (DSM-5-TR needs both domains)'
    else:
        tier, native = 'Minimal', 'No autistic traits described'
    return _level(tier, native, reasons, items)


def rule_psychosis(sents, sig):
    items = match_items(sents, PSYCHOSIS_ITEMS)
    command = find(sents, COMMAND_HALLUCINATIONS)
    positive = {k: v for k, v in items.items() if k in ('hallucinations', 'delusions')}
    current = {k: v for k, v in positive.items() if not v['past']}
    if command:
        items['command'] = {'label': 'Voices telling the person to harm', 'ref': 'DSM-5 psychosis dimension 1 (severe)', 'quote': _quote(command[0])}
    reasons = [f'{len(items)} of the DSM-5 psychosis symptom areas described.']
    if command or (current and (sig['suicidal'] or sig['impairment'])):
        tier, native = 'Severe', 'DSM-5 dimension rating severe: current symptoms with danger or marked distress'
    elif current:
        tier, native = 'Moderate', 'DSM-5 dimension rating moderate: current hallucinations or delusions'
    elif items:
        tier, native = 'Mild', 'DSM-5 dimension rating mild or equivocal: past, treated or negative symptoms only'
    else:
        tier, native = 'Minimal', 'No psychotic symptoms described'
    if positive and not current:
        reasons.append('The hallucinations or delusions described are in the past or treated.')
    return _level(tier, native, reasons, items)


RULES = {
    'Depression': ('ICD-10 depressive episode (Malaysia CPG); DEPTWEET levels; PHQ-9 and DASS-21 bands', rule_depression),
    'Anxiety': ('GAD-7 items and bands; DASS-21 anxiety bands; DSM-5-TR severity logic', rule_anxiety),
    'Stress': ('DASS-21 stress items and bands', rule_stress),
    'Suicidal risk': ('C-SSRS screener; UMD/CLPsych risk rubric; NICE NG225', rule_suicide),
    'Bipolar': ('DSM-5-TR manic episode criteria and severity specifiers', rule_bipolar),
    'Personality disorder': ('ICD-11 personality disorder severity', rule_personality),
    'PTSD': ('DSM-5-TR clusters B-E (PCL-5 screen, no severity levels)', rule_ptsd),
    'Eating disorder': ('DSM-5-TR frequency and BMI specifiers; SCOFF screen', rule_eating),
    'Substance use': ('DSM-5-TR substance use disorder criteria count', rule_substance),
    'ADHD': ('DSM-5-TR ADHD severity specifiers', rule_adhd),
    'Autism': ('DSM-5-TR autism support levels', rule_autism),
    'Psychosis': ('DSM-5 Clinician-Rated Dimensions of Psychosis Symptom Severity', rule_psychosis),
}


def shared_signals(sents):
    impairment = find(sents, IMPAIRMENT)
    duration = find(sents, DURATION)
    suicidal = find(sents, [p for _, _, ps in SUICIDE_STEPS for p in ps] + SUICIDE_BEHAVIOUR)
    psychotic = find(sents, PSYCHOTIC)
    return {
        'impairment': _quote(impairment[0], 140) if impairment else None,
        'duration': bool(duration),
        'suicidal': bool(suicidal),
        'psychotic': bool(psychotic and not _PAST_RE.search(psychotic[0])),
    }


def recent_questionnaires(rows, now=None):
    """rows: [{'scale': 'PHQ-9', 'score': 16, 'date': datetime}] -> only those inside their recall period."""
    now = now or datetime.now()
    keep = {}
    windows = {scale: days for pairs in QUESTIONNAIRE_FOR_TYPE.values() for scale, days in pairs}
    for r in sorted(rows or [], key=lambda r: r['date'], reverse=True):
        scale = r['scale']
        if scale in windows and scale not in keep and now - r['date'] <= timedelta(days=windows[scale]):
            keep[scale] = r
    return keep


# ---------------------------------------------------------------- profile
def build_profile(text, type_probs=None, severity_probs=None, questionnaires=None, crisis_terms=None,
                  include_threshold=0.15, now=None):
    """
    type_probs:      {type: probability} from the model (None if the model is not loaded)
    severity_probs:  {Minimal..Severe: probability} from the severity head (None if not loaded)
    questionnaires:  rows for recent_questionnaires()
    Returns the profile stored with the journal (see docs at the top of this module).
    """
    sents = sentences(text)
    sig = shared_signals(sents)
    recent = recent_questionnaires(questionnaires, now)
    type_probs = type_probs or {}
    sev_level = None
    if severity_probs:
        sev_level = max(severity_probs, key=severity_probs.get)

    profiles = []
    for ctype, (standard, rule) in RULES.items():
        result = rule(sents, sig)
        prob = type_probs.get(ctype)
        reasons = list(result['reasons'])
        tier = result['tier']
        native = result['standard_level']

        # Expert-annotated text severity (DepSeverity, DepSign) for depression
        if ctype == 'Depression' and sev_level and severity_probs[sev_level] >= 0.5 and RANK[sev_level] > RANK[tier] \
                and (prob or 0) >= include_threshold:
            reasons.append(f'Severity model trained on expert-annotated depression posts (DepSeverity, DepSign) '
                           f'rates the text {sev_level} ({severity_probs[sev_level]:.0%}).')
            tier, native = sev_level, f'{sev_level} (text severity model)'

        # The model reads suicidal risk but the wording rules found no stated suicidal thoughts: still send the
        # journal to a counselor (Moderate opens a triage case). Never lowers or replaces a C-SSRS result.
        if ctype == 'Suicidal risk' and (prob or 0) >= SUICIDE_REVIEW_PROBABILITY and RANK[tier] < RANK['Moderate']:
            tier, native = 'Moderate', 'Model flag for counselor review'
            reasons.append(f'The profiling model gives Suicidal risk {prob:.0%} (review flag from '
                           f'{SUICIDE_REVIEW_PROBABILITY:.0%}), but the journal does not state suicidal thoughts in words '
                           'the C-SSRS rules recognise. Ask directly about suicidal thoughts.')
            reasons.append('This is a MindVision review flag, not a C-SSRS or UMD level.')

        # Strong model signal with no specific symptoms described
        if prob is not None and prob >= 0.5 and tier == 'Minimal' and not result['evidence']:
            tier, native = 'Mild', 'Language closely matches this type, but specific symptoms are not described'
            reasons.append('Ask about this area: the wording matches it, but no standard symptom is named.')

        qs = []
        for scale, _days in QUESTIONNAIRE_FOR_TYPE.get(ctype, []):
            if scale in recent:
                row = recent[scale]
                band, q_tier = questionnaire_band(scale, row['score'])
                qs.append({'scale': scale, 'score': row['score'], 'max': QUESTIONNAIRE_MAX[scale], 'band': band,
                           'tier': q_tier, 'date': row['date'].strftime('%Y-%m-%d')})
                reasons.append(f'{scale} on {row["date"]:%d %b}: {row["score"]}/{QUESTIONNAIRE_MAX[scale]}, '
                               f'official band "{band}".')
                if RANK[q_tier] > RANK[tier]:
                    tier, native = q_tier, f'{scale} band: {band}'

        included = (prob is not None and prob >= include_threshold) or RANK[tier] >= RANK['Mild'] or bool(qs)
        if not included:
            continue
        profiles.append({
            'type': ctype, 'probability': None if prob is None else round(float(prob), 4),
            'tier': tier, 'standard_level': native, 'standard': standard,
            'reasons': reasons, 'evidence': result['evidence'][:6], 'questionnaires': qs,
            'cssrs_level': result.get('cssrs_level'),
            'affects_triage': ctype not in NON_RISK_TYPES,
        })

    if crisis_terms:
        sr = next((p for p in profiles if p['type'] == 'Suicidal risk'), None)
        if sr is None:
            profiles.append({'type': 'Suicidal risk', 'probability': type_probs.get('Suicidal risk'), 'tier': 'Severe',
                             'standard_level': 'Crisis language detected', 'standard': RULES['Suicidal risk'][0],
                             'reasons': [f'Crisis language: {", ".join(crisis_terms)}. Escalated to Severe for urgent review.'],
                             'evidence': [], 'questionnaires': [], 'cssrs_level': None, 'affects_triage': True})
        elif sr['tier'] != 'Severe':
            sr['tier'] = 'Severe'
            sr['reasons'].append(f'Crisis language: {", ".join(crisis_terms)}. Escalated to Severe for urgent review.')

    # Order: highest tier first; at the same tier suicidal risk leads, then the more probable type
    profiles.sort(key=lambda p: (RANK[p['tier']], p['type'] == 'Suicidal risk', p['probability'] or 0), reverse=True)
    risk = [p for p in profiles if p['affects_triage']]
    deciding = risk[0] if risk else None
    overall = deciding['tier'] if deciding else 'Minimal'

    ranked = sorted(type_probs.items(), key=lambda kv: kv[1], reverse=True)
    primary = next((t for t, _ in ranked if t != 'Normal'), None) if ranked else (profiles[0]['type'] if profiles else None)
    if ranked and ranked[0][0] == 'Normal' and overall == 'Minimal':
        primary = 'Normal'

    return {
        'version': '2.0',
        'types': [{'type': t, 'probability': round(float(p), 4)} for t, p in ranked],
        'text_severity': {'level': sev_level, 'probabilities': {k: round(float(v), 4) for k, v in (severity_probs or {}).items()}} if severity_probs else None,
        'profiles': profiles,
        'overall': {'tier': overall, 'deciding_type': deciding['type'] if deciding else None,
                    'primary_type': primary, 'crisis': bool(crisis_terms)},
        'signals': {'impairment': sig['impairment'], 'lasting': sig['duration']},
        'note': ('Levels follow each type\'s published standard applied to what the journal describes, '
                 'plus the official bands of recent questionnaires. This supports a counselor\'s judgement '
                 'and is not a diagnosis.'),
    }
