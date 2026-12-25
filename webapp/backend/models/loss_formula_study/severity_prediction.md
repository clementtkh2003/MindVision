# Severity formulas: screen and accuracy prediction (18 Dec 2026)

Research only: severity is not part of MindVision since 13 Dec 2026. All figures are on the 1,661 validation severity
posts (dataset/processed_profiler_v2_sev/val.csv, 45.5% Minimal, 1.7% Mild, 45.6% Moderate, 7.1% Severe). The test
split was not read.

## Screen (frozen run 6 encoder, output layers only, 3 seeds; screen_severity.json, screen_severity2.json)

Reading B (2-fold inside the validation posts, the fairer reading) accuracy / macro-F1:

| Formula | B accuracy | B macro-F1 |
|---|---|---|
| Ordinal log loss, alpha 1 (Castagnos et al., 2022) | 61.7% | 0.471 |
| Poly-1 (Leng et al., 2022) | 61.5% | 0.442 |
| Plain cross-entropy | 61.3% | 0.438 |
| Squared EMD (Hou et al., 2016) | 61.3% | 0.454 |
| Weighted CE, median level | 61.0% | 0.475 |
| CORN (Shi et al., 2023) | 60.9% | 0.455 |
| Weighted CE (runs 1-12) | 60.4% | 0.471 |
| Mixup (Zhang et al., 2018) | 60.4% | 0.469 |
| CDW-CE, alpha 2 (Polat et al., 2025) | 58.0% | 0.411 |
| SORD (Diaz & Marathe, 2019) | 53.4% | 0.403 |
| CORAL (Cao et al., 2020) | 49.2% | 0.367 |
| Binomial unimodal (Beckham & Pal, 2017) | 44.8% | 0.349 |
| Regression (MSE, rounded) | 38.2% | 0.321 |

All 21 formulas lie within 1.3 points of weighted CE or below it; seed-to-seed spread is 0.2-1.5 points.

## How well the screen predicts full training

| | Screen, reading A | Screen, reading B | Full training |
|---|---|---|---|
| Weighted CE (run 6) | 58.0% | 60.4% | 65.44% |
| CORN (run 14) | 63.1% | 60.9% | 64.84% (CI of the difference -2.5 to +1.4 points) |

CORN's +5.1 points in reading A became -0.6 in full training, so screen gains do not carry over; full training adds
about 4-5 points to reading B for both, whatever the formula.

## Limits measured (severity_ceiling.json)

- Best decision rule on run 6's own outputs (per-level offsets): 66.5% fitted on the validation answers themselves
  (an optimistic bound), 64.8% fitted fairly (2-fold).
- More data: +0.8 points per doubling of the training rows (61.0% expected at 2x, 61.7% at 4x, frozen encoder).
- DepSign's annotators: Cohen's kappa 0.686 (Kayalvizhi & Thenmozhi, 2022), about 82% raw agreement on these level
  shares; no model can be expected to agree with the labels much more often than two annotators agree with each other.
- Repeated DepSign texts with conflicting labels: 145 texts, 391 of 16,632 rows (2.4%); not the limiting factor.
- Published: DepSign 2022 best accuracy 67.1% of 31 teams; the 2023 edition's best macro-F1 0.584.

## Prediction for full training (same data, run 6's recipe, only the severity formula changed)

| Formula | Predicted validation accuracy |
|---|---|
| Ordinal log loss (alpha 1), or OLL + CE | 64-67% (most likely about 65.5%) |
| Poly-1, squared EMD, weighted CE with median level | 63-66% |
| Mixup | 63-66% |
| CDW-CE alpha 2, SORD, CORAL, binomial, regression | below run 6 (about 55-63%) |

Basis: run 6's 65.44% plus the reading-B difference against weighted CE, with a +/-2 point band (run 14's CI) and
capped by the 66.5% decision-rule bound. No formula is expected to reach 70%, and 80% is out of reach on this data:
it would need labels more consistent than the annotators' own agreement allows.
