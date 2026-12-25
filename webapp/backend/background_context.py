"""Background answers (age group, gender, employment) on the depression severity strip.

Used only for the depression severity shown on Depression journals (counselors and admins only,
display only; since 20 Dec 2026, the user's choice, design B of
static/design_samples/severity_background_designs.html). Triage, the type bars and every level a
case opens are not touched: risk_analyzer reads run 6's severity after triage_decision and this
module after that.

Source of the figures: Bradshaw et al., "Demographic variation in symptoms of depression and
anxiety across 22 Global Flourishing Study countries", Communications Medicine (2026),
doi:10.1038/s43856-025-01366-9; N = 202,898 adults in 22 countries. The shares are the
"depression" proportions of the meta-analysed tables; all adults 0.33. They are the same
figures MindVision used for its risk index until 13 Dec 2026 (the anxiety column is not used).

Project choices (NOT from the paper, and not checked on data, because no dataset here has both
journal text and these answers):
  - each answered group gives an odds ratio against all adults, OR = odds(share) / odds(0.33);
  - the groups are combined as a weighted mean of their log odds ratios, age 40%, employment 40%,
    gender 20% (the weights of the old risk index), over the questions answered;
  - the odds of Moderate or Severe in run 6's reading are multiplied by that odds ratio and the
    four probabilities are rescaled within the two halves (Minimal + Mild, Moderate + Severe).
Gender "Other" is left out: the paper's estimate rests on very few respondents (confidence
interval 0.04-0.60). "Prefer not to say" and the three older employment answers kept for old
accounts (Unemployed, Unable to work, Other) have no figure and are left out too.
"""
import math

ALL_ADULTS = 0.33
SOURCE = "Global Flourishing Study (Bradshaw et al., 2026)"

# question -> (weight, {answer: share of adults in that group with depression symptoms})
FIGURES = {
    "Age group": (0.40, {
        "18–24": 0.40, "25–29": 0.35, "30–39": 0.33, "40–49": 0.30,
        "50–59": 0.28, "60–69": 0.25, "70–79": 0.23, "80 or older": 0.16,
    }),
    "Employment": (0.40, {
        "Unemployed and looking for a job": 0.42, "Student": 0.37, "None of these/other": 0.37,
        "Homemaker": 0.33, "Employed by an employer": 0.30, "Self-employed": 0.29, "Retired": 0.24,
    }),
    "Gender": (0.20, {"Female": 0.32, "Male": 0.29}),
}
_FIELDS = {"Age group": "age_group", "Employment": "employment_status", "Gender": "gender"}

NOTE = ("With background: the odds of Moderate or Severe are multiplied by the odds ratio of the client's "
        "groups in the Global Flourishing Study (age 40%, employment 40%, gender 20%). A project formula, "
        "not checked on data: no dataset here has both journals and these answers.")


def _log_odds_ratio(share):
    return math.log(share / (1 - share)) - math.log(ALL_ADULTS / (1 - ALL_ADULTS))


def factors(answers):
    """The answered questions that have a figure: [{question, answer, share, weight}]."""
    answers = answers or {}
    out = []
    for question, (weight, table) in FIGURES.items():
        value = str(answers.get(_FIELDS[question]) or "").strip().replace("-", "–")
        if value in table:
            out.append({"question": question, "answer": value, "share": table[value], "weight": weight})
    return out


def adjust(probabilities, answers):
    """Run 6's depression severity probabilities shifted by the client's background answers.

    Returns None when no answered question has a figure, else
    {source, factors, odds_ratio, probabilities, level, note}."""
    used = factors(answers)
    if not used or not probabilities:
        return None
    total = sum(f["weight"] for f in used)
    odds_ratio = math.exp(sum(f["weight"] * _log_odds_ratio(f["share"]) for f in used) / total)
    p = {k: float(probabilities.get(k) or 0.0) for k in ("Minimal", "Mild", "Moderate", "Severe")}
    high = p["Moderate"] + p["Severe"]
    if 0.0 < high < 1.0:
        odds = high / (1 - high) * odds_ratio
        new_high = odds / (1 + odds)
        up, down = new_high / high, (1 - new_high) / (1 - high)
        p = {k: v * (up if k in ("Moderate", "Severe") else down) for k, v in p.items()}
    p = {k: round(v, 4) for k, v in p.items()}
    return {
        "source": SOURCE,
        "factors": used,
        "odds_ratio": round(odds_ratio, 3),
        "probabilities": p,
        "level": max(p, key=p.get),
        "note": NOTE,
    }


def summary(background):
    """One line for AIRiskProfile.demographic_factor_notes (stored unencrypted, so no severity in it)."""
    if not background:
        return None
    parts = "; ".join(f"{f['question'].lower()} {f['answer']} ({f['share']:.0%})" for f in background["factors"])
    return (f"{SOURCE}, depression symptoms by group (all adults {ALL_ADULTS:.0%}): {parts}. "
            f"Odds ratio {background['odds_ratio']:.2f} on Moderate or Severe.")
