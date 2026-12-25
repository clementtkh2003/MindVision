# Journal wording that opens a triage case (checked 19 Dec 2026)

Source: `_CRISIS_PATTERNS` in `webapp/backend/risk_analyzer.py`. The check is case-insensitive and straightens curly
apostrophes first. Any match opens a **Severe** case, whatever type the model reads. The list is the same for every
type. Since 19 Dec 2026 each issue also has warning wording of its own: see the section at the end.

| # | Pattern (plain words) | Examples that match |
|---|---|---|
| 1 | suicide, suicidal, suicidality | "I feel suicidal", "thinking about suicide" |
| 2 | kill myself, killing myself | "I want to kill myself" |
| 3 | end my life, end this life, ending ... | "I want to end my life" |
| 4 | end it all | "I just want to end it all" |
| 5 | take my life, take my own life | "I might take my own life" |
| 6 | want / wanna / going / plan / planning (to) die | "I want to die", "I wanna die", "planning to die" |
| 7 | better off dead | "everyone is better off dead" |
| 8 | no reason to live | "I have no reason to live" |
| 9 | don't / dont / do not want to live / be alive / wake up | "I don't want to wake up tomorrow" |
| 10 | self harm, self-harm, selfharm, self-harming | "self-harming again" |
| 11 | hurt / cut / cutting / harm / harming myself | "I cut myself", "I hurt myself last night" |
| 12 | overdose, overdosing | "I took an overdose" |

The other way a journal opens a case: the model's **Suicidal risk** probability is 15% or more (a **Moderate** case,
the suicide review flag). PHQ-9, GAD-7 and DASS-21 open cases through their own bands, and PHQ-9 item 9 above 0 opens a
Severe one.

## By type

| Type | Opens a case when |
|---|---|
| Suicidal risk | any wording above (Severe), or its probability is 15% or more (Moderate) |
| Depression, Anxiety, Stress, Bipolar, PTSD, Psychosis, Substance use, Normal | only the same wording above, or a Suicidal risk probability of 15% or more on the same journal |

Nothing else about these types opens a case. Run 6's depression severity is shown for reference only and opens none.

## Tested phrases that do NOT match (no case unless Suicidal risk is 15% or more)

"I want to disappear", "I can't go on", "I wish I wasn't here", "kms", "I want to sleep forever", "I wish I could die",
"I don't want to exist", "I want it to be over", "hang myself", "jump off a bridge", "slit my wrists",
"I'd rather be dead", "I od'd last week", "I heard voices telling me to jump", "I want to hurt someone",
"I'm going to kill him".

## Tested phrases that match but are not crises (false alarms)

"the dog is going to die" (going to die), "cut myself shaving" (cut myself).

---

# Warning wording for every type (in the app since 19 Dec 2026)

Approved by the user on 19 Dec 2026 ("as proposed", not gated by the model's type probability) and wired into `risk_analyzer.triage_decision` from `webapp/backend/warning_wording.py`. Tests: `webapp/tests/test_warning_wording.py` (40 checks). The tables below are the proposal as measured before it was added.

Built by `webapp/backend/crisis_wording_study.py`:

- **mine:** the phrases that set each type's training posts apart from the other types' posts (weighted log-odds, Monroe et al., 2008), in `models/crisis_wording_study/mined_phrases.json`.
- **Picking:** from those, I kept only phrases that match a warning sign the type's standard lists. Phrases that only name the condition ("my anxiety", "with schizophrenia") were left out, because they would open a case for almost every post of that type.
- **measure:** run 13's saved probabilities, so the cases can be counted without the model. Results in `models/crisis_wording_study/measurement.json`.
- **Patterns:** they are in `webapp/backend/crisis_wording_candidates.py`.

Caveat: after the first measurement I tightened six patterns that caught everyday posts (bank "withdrawals", internet "blackout", "3 kms", "shoot up Route 5", news about "being raped", "controlling my thoughts"). I found those on the validation Normal posts and the Hasan control posts, so the false-alarm figures below are not a blind check.

| Type | Group | Level | Example wording |
|---|---|---|---|
| Any type | harm to others | Severe | "want to kill him", "going to hurt someone", "shoot up the school" |
| Suicidal risk | more suicide wording | Severe | "wish I was dead", "I'd rather be dead", "wish I could die", "don't want to be here anymore", "hang myself", "slit my wrists", "jump off a bridge", "unalive", "never wake up again" |
| Suicidal risk | feeling a burden | Moderate | "I'm a burden", "better off without me" |
| Depression | cannot function | Moderate | "can't get out of bed", "haven't left my room in days", "stopped eating", "haven't eaten in days", "can't function" |
| Depression | hopeless or worthless | Moderate | "I feel hopeless", "so worthless", "no point in living", "nothing matters anymore", "given up on life" |
| Anxiety | panic that does not stop | Moderate | "panic attacks every day", "daily panic attacks", "can't stop shaking", "can't breathe" |
| Anxiety | cannot leave the house | Moderate | "can't leave the house", "haven't left the house in weeks" |
| Stress | cannot cope | Moderate | "can't cope", "reached my breaking point", "having a breakdown", "everything is falling apart", "so overwhelmed", "can't handle it anymore" |
| Substance use | losing control of use | Moderate | "relapsed", "withdrawal symptoms", "going through withdrawal", "blacked out", "drinking every day", "can't stop drinking/using", "drove drunk", "shooting up heroin" |
| Psychosis | voices that give orders | Severe | "the voices are telling me to hurt / kill / jump" |
| Psychosis | hallucinations or paranoia | Moderate | "hearing voices", "voices in my head", "seeing things that aren't there", "they're watching me / following me", "out to get me", "someone is reading my mind", "psychotic episode" |
| Bipolar | mania signs | Moderate | "haven't slept in days", "I'm manic", "manic episode", "spent all my savings", "spending spree", "stopped taking my meds / lithium" |
| PTSD | reliving the trauma | Moderate | "flashbacks", "nightmares every night", "night terrors", "I keep dissociating", "reliving it" |
| PTSD | abuse or assault | Moderate | "I was raped / sexually assaulted / abused", "he abused me" |

## What it would change: posts that open a case

Current rule = crisis wording or Suicidal risk at 15% or more.

| Posts | Validation: now | Validation: with the new wording | Hasan: now | Hasan: with the new wording |
|---|---|---|---|---|
| Normal / Hasan control | 4.5% | 4.8% | 4.9% | 5.1% |
| Depression | 56.2% | 58.7% | 52.1% | 56.7% |
| Anxiety | 7.7% | 11.3% | 10.6% | 17.1% |
| Stress | 2.2% | 4.4% | (not in Hasan) | |
| Suicidal risk / Hasan suicidal | 91.0% | 92.3% | 89.1% | 90.5% |
| Substance use | 9.0% | 23.3% | (not in Hasan) | |
| Psychosis | 9.3% | 23.0% | 9.2% | 25.0% |
| Bipolar | 16.7% | 30.5% | 14.0% | 28.6% |
| PTSD | 15.3% | 36.0% | 18.1% | 54.3% |
| Hasan non-suicidal | | | 16.4% | 24.9% |
| Hasan ADHD (not a type) | | | 4.5% | 8.2% |

- **Gated variant:** a type's Moderate wording counts only when the model gives that type 15% or more. It opens a little less: PTSD 34.0% / 50.3%, Psychosis 21.0% / 21.7%, Stress 3.3%, Normal 4.5% / 5.0%.
- **Known limits:** a regex does not see negation ("I don't hear voices" still matches). One validation Normal post matched "shoot up the school": a teacher writing about pupils.
