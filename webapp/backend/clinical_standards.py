"""
MindVision level guide: what each level (Minimal, Mild, Moderate, Severe) of each of the 8 issues looks like in
its published standard, for the counselor's reference.

Since 13 Dec 2026 MindVision does not grade journals (the user's choice): the journal analysis gives only the
probability of each type (Normal + the 8 issues, risk_analyzer.py), and a journal opens a triage case only for
crisis wording or a Suicidal risk probability at or above SUICIDE_REVIEW_PROBABILITY. The rules engine that used
to grade each issue from the journal text, the severity output of the model and the risk index were removed; the
code as it was is kept in D:\\Project Development\\MindVision_archive_20261202\\severity_removal_20261213.

What stays here is reference text, shown when a counselor points at an issue's probability bar on the client
record (client_detail.html, through triage_module.client_detail): per level, the standard's definition, the
behaviour a journal at that level typically describes and the questionnaire bands; then the signs the standard
lists. PHQ-9, GAD-7 and DASS-21 keep their own official bands and triage (common.py, assessment_module.py).

  Depression            ICD-10 depressive episode count rule (Malaysia CPG), DEPTWEET text levels
                        (Kabir et al., 2023), PHQ-9 and DASS-21 bands
  Anxiety               GAD-7 symptom items and bands (Spitzer et al., 2006), DASS-21 anxiety bands
  Stress                DASS-21 stress items and bands (Lovibond & Lovibond, 1995)
  Suicidal risk         C-SSRS screener steps (Posner et al., 2011), UMD/CLPsych risk signs (Shing et al., 2018)
  Bipolar               DSM-5-TR manic episode criteria B1-B7 and severity specifiers
  PTSD                  DSM-5-TR symptom clusters B-E as used by the PCL-5 (screen; no severity levels)
  Substance use         DSM-5-TR substance use disorder criteria count (2-3 mild, 4-5 moderate, 6+ severe)
  Psychosis             DSM-5 Clinician-Rated Dimensions of Psychosis Symptom Severity

It supports a counselor's judgement; it is not a diagnosis.
"""

TIERS = ['Minimal', 'Mild', 'Moderate', 'Severe']
# The 8 issues MindVision profiles, and the model outputs it keeps (a model's other type outputs are ignored)
ISSUES = ['Depression', 'Anxiety', 'Stress', 'Suicidal risk', 'Substance use', 'Psychosis', 'Bipolar', 'PTSD']
MODEL_TYPES = ['Normal', *ISSUES]
# Suicidal risk probability from which a journal opens a triage case for counselor review even when no crisis wording
# is found. Highest F2 score on the validation split (choose_suicide_cutoff.py); a MindVision flag, not a published
# cut-off. risk_analyzer reads it when a journal is analysed, so script_options.apply_suicide_cutoff can set a
# candidate model's own value. 0.15 for the deployed model (run 13, since 14 Dec 2026; 0.20 for run 6 before it).
SUICIDE_REVIEW_PROBABILITY = 0.15

STANDARDS = {
    'Depression': 'ICD-10 depressive episode (Malaysia CPG); DEPTWEET levels; PHQ-9 and DASS-21 bands',
    'Anxiety': 'GAD-7 items and bands; DASS-21 anxiety bands; DSM-5-TR severity logic',
    'Stress': 'DASS-21 stress items and bands',
    'Suicidal risk': 'C-SSRS screener; UMD/CLPsych risk rubric; NICE NG225',
    'Substance use': 'DSM-5-TR substance use disorder criteria count',
    'Psychosis': 'DSM-5 Clinician-Rated Dimensions of Psychosis Symptom Severity',
    'Bipolar': 'DSM-5-TR manic episode criteria and severity specifiers',
    'PTSD': 'DSM-5-TR clusters B-E (PCL-5 screen, no severity levels)',
}

# ---------------------------------------------------------------- questionnaire bands
QUESTIONNAIRE_BANDS = {
    # (lower bound, band name, MindVision level)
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
# Which questionnaire scale belongs to which issue, with the scale's own recall period in days
QUESTIONNAIRE_FOR_TYPE = {
    'Depression': [('PHQ-9', 14), ('DASS-21 depression', 7)],
    'Anxiety': [('GAD-7', 14), ('DASS-21 anxiety', 7)],
    'Stress': [('DASS-21 stress', 7)],
}

# ---------------------------------------------------------------- level guide
# 'standard': how the standard (or, where it has no text levels, MindVision's guide to it) describes the level;
# 'behaviour': what a journal at that level typically describes.
DAILY_LIFE = ('Effect on daily life: missing or failing work, classes or exams, not getting out of bed or leaving '
              'the house, not coping or looking after oneself, pushing people away.')
_LEVEL_TEXT = {
    'Depression': {
        'Minimal': ('Below the ICD-10 count for a depressive episode.',
                    'Passing sadness or tiredness; no lasting low mood or loss of interest with other symptoms.'),
        'Mild': ('ICD-10 mild: at least 2 typical + 2 common symptoms. DEPTWEET mild: a typical symptom with '
                 '2 common ones, or with 1 common one that is lasting.',
                 'Low mood or loss of interest for weeks, with e.g. poor sleep or low confidence; still managing daily life.'),
        'Moderate': ('ICD-10 moderate: at least 2 typical + 3 common symptoms. DEPTWEET moderate: a typical symptom '
                     'with an effect on daily life.',
                     'Low mood and tiredness that stop them working, studying or looking after themselves.'),
        'Severe': ('ICD-10 severe: all 3 typical + at least 4 common symptoms. DEPTWEET severe: suicidal thoughts '
                   'or psychotic features with depressive symptoms.',
                   'Pervasive low mood, no interest in anything, exhaustion, worthlessness or hopelessness, '
                   'often with thoughts of death or suicide.'),
    },
    'Anxiety': {
        'Minimal': ('At most 1 anxiety sign and no panic attacks.',
                    'Ordinary worry about a specific event.'),
        'Mild': ('At least 2 anxiety signs, or panic attacks alone.',
                 'Feeling on edge and worrying a lot, but still manageable.'),
        'Moderate': ('At least 4 signs; or 2 signs with an effect on daily life; or panic attacks with another sign.',
                     'Worry they cannot control, restlessness or panic that disrupts sleep, study or work.'),
        'Severe': ('At least 8 signs; or 5 signs with an effect on daily life; or panic attacks with an effect on '
                   'daily life (DSM-5-TR severity logic).',
                   'Constant fear and panic attacks; avoiding places or people; unable to function.'),
    },
    'Stress': {
        'Minimal': ('At most 1 DASS-21 stress item.', 'Everyday pressure that they handle.'),
        'Mild': ('2 stress items.', 'Hard to wind down, a little touchy or tense.'),
        'Moderate': ('At least 3 stress items, or 2 with an effect on daily life.',
                     'Agitated, over-reacting and unable to relax; feeling overwhelmed by demands.'),
        'Severe': ('At least 5 stress items with an effect on daily life.',
                   'Constantly on edge and overwhelmed, with work, study or relationships suffering.'),
    },
    'Suicidal risk': {
        'Minimal': ('No suicidal thoughts or risk signs.', 'No mention of death, suicide or hopelessness.'),
        'Mild': ('One kind of risk sign without suicidal thoughts (UMD low).',
                 'For example feeling like a burden, hopeless, cut off from people, or a past attempt.'),
        'Moderate': ('Two or more kinds of risk sign without suicidal thoughts (UMD moderate). MindVision opens a case '
                     f'for review when the model gives Suicidal risk {SUICIDE_REVIEW_PROBABILITY:.0%} or more '
                     '(a MindVision flag, not a C-SSRS level).',
                     'Hopeless and feeling a burden, or wording close to suicidal posts: ask directly about suicidal thoughts.'),
        'Severe': ('Any suicidal thought or behaviour on the C-SSRS screener (wish to be dead, thoughts, method, '
                   'intent, plan, attempt or self-harm). MindVision opens an urgent case when a journal uses crisis '
                   'wording (NICE NG225: for deciding how quickly to review, not to predict risk).',
                   'Wishing to be dead, thinking about suicide or a method, a plan or intent, or recent self-harm.'),
    },
    'Substance use': {
        'Minimal': ('No alcohol or drug use, or fewer than 2 of the 11 DSM-5-TR criteria.',
                    'Social or occasional use without problems.'),
        'Mild': ('DSM-5-TR mild: 2-3 criteria.', 'Using more than planned and trying to cut down.'),
        'Moderate': ('DSM-5-TR moderate: 4-5 criteria.', 'Cravings, missed obligations and use despite problems.'),
        'Severe': ('DSM-5-TR severe: 6 or more criteria.',
                   'Tolerance or withdrawal, hazardous use, and giving up activities or relationships.'),
    },
    'Psychosis': {
        'Minimal': ('No psychotic symptoms.', 'No unusual perceptions or beliefs.'),
        'Mild': ('DSM-5 dimension mild or equivocal: hallucinations or delusions only in the past or treated, or '
                 'only disorganised thinking or negative symptoms.',
                 'Voices that stopped with medication; flat emotions or withdrawing from everyone.'),
        'Moderate': ('DSM-5 dimension moderate: current hallucinations or delusions.',
                     'Hearing or seeing things others do not; believing they are watched or followed.'),
        'Severe': ('DSM-5 dimension severe: voices telling them to harm; or current symptoms with suicidal thoughts '
                   'or an effect on daily life.',
                   'Command voices, or distressing symptoms with thoughts of suicide or unable to function.'),
    },
    'Bipolar': {
        'Minimal': ('No current manic symptoms, or some (mood swings, 1-2 symptoms) below the DSM-5-TR count.',
                    'Ups and downs without a clear manic spell.'),
        'Mild': ('DSM-5-TR mild: just meets the count: 3 or more of B1-B7, or elevated or irritable mood with 2 or more.',
                 'A spell of little sleep, racing thoughts and talking fast.'),
        'Moderate': ('DSM-5-TR moderate: meets the count with a marked increase in activity or risky behaviour.',
                     'Spending sprees, reckless decisions, or taking on far too many projects.'),
        'Severe': ('DSM-5-TR severe: meets the count with psychotic features or supervision needed to prevent harm.',
                   'Hospital admission, police involvement, or someone has to watch them.'),
    },
    'PTSD': {
        'Minimal': ('No PTSD pattern.', 'No trauma symptoms mentioned.'),
        'Mild': ('Partial PTSD pattern: a traumatic event with at least 1 symptom cluster, or 2 clusters.',
                 'A past trauma with some nightmares or avoidance.'),
        'Moderate': ('Probable PTSD pattern (the PCL-5 has no severity levels): a traumatic event with intrusions and '
                     '3 or more clusters, or all 4 clusters.',
                     'Flashbacks or nightmares, avoiding reminders, feeling numb or to blame, always on guard.'),
        'Severe': ('Probable PTSD pattern with danger signs: suicidal thoughts or psychotic features.',
                   'Trauma symptoms together with thoughts of suicide or losing touch with reality.'),
    },
}
# The signs each standard lists (the names only)
_SIGNS = {
    'Depression': [('Typical (ICD-10)', ['Depressed mood', 'Loss of interest or pleasure', 'Low energy or tiredness']),
                   ('Common (ICD-10)', ['Poor concentration', 'Low self-esteem or confidence', 'Guilt or worthlessness',
                                        'Bleak or pessimistic view of the future', 'Disturbed sleep', 'Appetite change',
                                        'Ideas or acts of self-harm or suicide'])],
    'Anxiety': [('Anxiety signs (GAD-7 and others)',
                 ['Feeling nervous, anxious or on edge', 'Not able to stop or control worrying',
                  'Worrying too much about different things', 'Trouble relaxing', 'So restless it is hard to sit still',
                  'Easily annoyed or irritable', 'Afraid that something awful might happen', 'Panic attacks',
                  'Racing heart, breathing difficulty or trembling', 'Avoiding situations out of fear'])],
    'Stress': [('DASS-21 stress items',
                ['Hard to wind down', 'Over-reacting to situations', 'Using a lot of nervous energy', 'Getting agitated',
                 'Difficult to relax', 'Intolerant of anything that gets in the way', 'Rather touchy',
                 'Overwhelmed by pressure or demands'])],
    'Suicidal risk': [('C-SSRS steps', ['Wish to be dead (C-SSRS 1)', 'Thoughts of suicide (C-SSRS 2)',
                                        'Thinking about a method (C-SSRS 3)', 'Some intent to act (C-SSRS 4)',
                                        'A plan with intent (C-SSRS 5)']),
                      ('UMD risk signs', ['Feeling like a burden (UMD: thoughts)',
                                          'Hopelessness that things will get better (UMD: feelings)',
                                          'Cut off from other people (UMD: context)',
                                          'A previous suicide attempt (UMD: context)'])],
    'Substance use': [('DSM-5-TR criteria',
                       ['Using more or for longer than intended', 'Wanting or failing to cut down',
                        'Much time spent getting, using or recovering', 'Craving',
                        'Failing obligations at work, school or home', 'Using despite relationship problems',
                        'Giving up important activities', 'Use in physically hazardous situations',
                        'Use despite physical or mental health problems', 'Tolerance', 'Withdrawal'])],
    'Psychosis': [('DSM-5 symptom areas', ['Hallucinations', 'Delusions or paranoia', 'Disorganised thinking or speech',
                                           'Negative symptoms: flat emotion, withdrawal'])],
    'Bipolar': [('DSM-5-TR manic symptoms B1-B7',
                 ['Inflated self-esteem or grandiosity', 'Decreased need for sleep', 'More talkative or pressured speech',
                  'Racing thoughts or flight of ideas', 'Distractibility', 'Increased goal-directed activity or agitation',
                  'Risky activities such as spending sprees or reckless decisions'])],
    'PTSD': [('DSM-5-TR clusters', ['Intrusions: flashbacks, nightmares or intrusive memories',
                                    'Avoiding reminders of the event',
                                    'Negative thoughts and mood: self-blame, detachment, numbness',
                                    'Arousal: hypervigilance, startle, being on guard'])],
}


def _questionnaire_ranges(issue):
    """{level: ['PHQ-9 10-19 (moderate, moderately severe), last 14 days', ...]} from QUESTIONNAIRE_BANDS."""
    out = {t: [] for t in TIERS}
    for scale, days in QUESTIONNAIRE_FOR_TYPE.get(issue, []):
        bands = QUESTIONNAIRE_BANDS[scale]
        merged = {}
        for i, (low, name, tier) in enumerate(bands):
            high = bands[i + 1][0] - 1 if i + 1 < len(bands) else QUESTIONNAIRE_MAX[scale]
            lo, hi, names = merged.get(tier, (low, high, []))
            merged[tier] = (min(lo, low), max(hi, high), names + [name.lower()])
        for tier, (lo, hi, names) in merged.items():
            out[tier].append(f'{scale} {lo}-{hi} ({", ".join(names)}), last {days} days')
    return out


def level_reference():
    """Per issue: standard, signs and, per level, the standard's description, typical behaviour and questionnaire bands."""
    ref = {}
    for issue in ISSUES:
        q = _questionnaire_ranges(issue)
        ref[issue] = {
            'standard': STANDARDS[issue],
            'signs': [{'group': g, 'items': list(items)} for g, items in _SIGNS[issue]],
            'levels': [{'tier': t, 'standard': _LEVEL_TEXT[issue][t][0], 'behaviour': _LEVEL_TEXT[issue][t][1],
                        'questionnaires': q[t]} for t in TIERS],
        }
    return {'issues': ref, 'daily_life': DAILY_LIFE,
            'notes': ['A reference for the counselor: MindVision sets no level from a journal. The bar is the model\'s '
                      'probability that the journal shows this type; on a Depression journal the depression severity '
                      'above the chart is the run 6 model\'s reading, shown for reference only.',
                      'A journal opens a triage case only for crisis wording (Severe) or a Suicidal risk probability of '
                      f'{SUICIDE_REVIEW_PROBABILITY:.0%} or more (review flag, Moderate). PHQ-9, GAD-7 and DASS-21 '
                      'results open one at Moderate or Severe.',
                      'This supports a counselor\'s judgement; it is not a diagnosis.']}
