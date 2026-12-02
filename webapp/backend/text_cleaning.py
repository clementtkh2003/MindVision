"""Text cleaning shared by model training (profiling_data.py) and prediction (risk_analyzer.py).

The depression and suicidal-risk posts in the Sarkar (2024) data differ from every other source in
writing style, so the model is given only the words:
- Contractions are written out in full ("I've" -> "I have", "can't" -> "cannot"). Sarkar's posts were
  published with contractions already expanded, or broken into fragments such as "don t"; without this
  the first model learned that an apostrophe means "not depression".
- Punctuation is removed. Only 28-30% of the depression and suicidal-risk posts end with . ! or ?
  (62-82% for every other type); the second model learned that full stops mean "not depression"
  (style_probe.py, models/mindvision_profiler_v2_run2/punctuation_rates.json).
The standards engine (clinical_standards.py) reads the raw journal, not this cleaned text.
"""
import html
import re

_URL_RE = re.compile(r'https?://\S+|www\.\S+')
_SUB_RE = re.compile(r'(?<!\w)/?r/\w+', re.IGNORECASE)       # forum names would give the label away
_ZW_RE = re.compile(r'[​‌‍﻿\xa0]')
_SPACE_RE = re.compile(r'\s+')
_QUOTE_RE = re.compile(r'[’‘ʼ`´]')
_MOJIBAKE_RE = re.compile(r'[âÃ][\x80-\xbf]')
_PUNCT_RE = re.compile(r'[^\w\s]|_')

_NEG = r'(?:do|does|did|is|are|was|were|has|have|had|could|would|should|must|might|need|ai|wo|ca|sha)'
_CONTRACTIONS = [
    (re.compile(r"\bwon'?t\b|\bwon t\b", re.I), 'will not'),
    (re.compile(r"\bcan'?t\b|\bcan t\b", re.I), 'cannot'),
    (re.compile(r"\bshan'?t\b|\bshan t\b", re.I), 'shall not'),
    (re.compile(r"\bain'?t\b|\bain t\b", re.I), 'is not'),
    (re.compile(r"\b(" + _NEG + r")n'?t\b|\b(" + _NEG + r")n t\b", re.I), lambda m: (m.group(1) or m.group(2)) + ' not'),
    (re.compile(r"\blet'?s\b(?=\s)", re.I), 'let us'),
    (re.compile(r"\b(it|that|what|there|here|he|she|who|where|how|everything|nothing|someone|everyone)'s\b", re.I), r'\1 is'),
    (re.compile(r"\b(it|that|what|there|here|he|she) s\b", re.I), r'\1 is'),
    (re.compile(r"\b(i)'?m\b|\b(i) m\b", re.I), lambda m: (m.group(1) or m.group(2)) + ' am'),
    (re.compile(r"\b(i|you|we|they|who|would|could|should|might|must)'ve\b|\b(i|you|we|they) ve\b", re.I),
     lambda m: (m.group(1) or m.group(2)) + ' have'),
    (re.compile(r"\b(you|we|they|who|what|there)'re\b|\b(you|we|they) re\b", re.I), lambda m: (m.group(1) or m.group(2)) + ' are'),
    (re.compile(r"\b(i|you|we|they|he|she|it|that|there|who)'ll\b|\b(i|you|we|they) ll\b", re.I),
     lambda m: (m.group(1) or m.group(2)) + ' will'),
    (re.compile(r"\b(i|you|we|they|he|she|it|that|there|who)'d\b|\b(i|you|we|they) d\b", re.I),
     lambda m: (m.group(1) or m.group(2)) + ' would'),
]


def _fix_mojibake(text):
    """UTF-8 text that was decoded as Latin-1 (e.g. 'â\\x80\\x99' for an apostrophe)."""
    if not _MOJIBAKE_RE.search(text):
        return text
    try:
        return text.encode('latin-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def straighten_quotes(text):
    """Phone keyboards type a curly apostrophe; one character replaces one, so positions do not move."""
    return _QUOTE_RE.sub("'", text)


def expand_contractions(text):
    text = straighten_quotes(text)
    for pattern, repl in _CONTRACTIONS:
        text = pattern.sub(repl, text)
    return text.replace("'", '')       # what is left is mostly possessive 's ("mom's" -> "moms")


def remove_punctuation(text):
    """Everything but letters, digits and spaces becomes a space (also emoji and symbols)."""
    return _PUNCT_RE.sub(' ', text)


def clean_text(text):
    """Same cleaning at training and prediction time."""
    if not isinstance(text, str):
        return ''
    text = html.unescape(html.unescape(text))
    text = _fix_mojibake(text)
    text = _ZW_RE.sub(' ', text)
    text = _URL_RE.sub(' ', text)
    text = _SUB_RE.sub(' this group ', text)
    text = expand_contractions(text)
    text = remove_punctuation(text)
    return _SPACE_RE.sub(' ', text).strip()
