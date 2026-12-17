# Screening evaluation (v2)

- **Run:** 2026-12-17 14:29 UTC. AI steps: stand-ins (bag-of-words embeddings and a lexical reader stand in for the AI; `--ai live` uses the configured AI).
- **Set:** the labelled scenarios of `hv synth-resumes --scenarios`: 4 jobs, 12 families, 4 variants. Each candidate is the parse a perfect reader would make, as of 2026-12-15, so parsing is left out (`hv eval-resumes` measures it). Dev is variants 0 and 1, test 2 and 3.
- **Targets (ADR-0099), on test:** NDCG@10 ≥ 0.80, skill matches precision and recall ≥ 0.95, eligibility accuracy ≥ 0.95: met.
- **Versions:** evidence prompt `screening-evidence-v1`, scoring v2.

## Dev, with the settings before calibration

| Measure | Value |
|---|---|
| Candidates screened | 96 |
| NDCG@10 (mean of the jobs) | 1.000 |
| P@10 / R@10 (grade 2 and up) | 1.00 / 0.71 |
| Skill matches: precision / recall | 0.995 / 1.000 |
| Skill level right, of those found | 100.0% |
| Responsibilities: precision / recall | 0.925 / 1.000 |
| Eligibility accuracy | 100.0% |
| Evidence coverage (mean) / in review | 100.0% / 0.0% |
| Seconds per candidate: p50 / p95 / total | 0.21 / 0.34 / 21 |

| Job | NDCG@10 | P@10 | R@10 |
|---|---|---|---|
| backend | 1.000 | 1.00 | 0.71 |
| data | 1.000 | 1.00 | 0.71 |
| devops | 1.000 | 1.00 | 0.71 |
| frontend | 1.000 | 1.00 | 0.71 |

| Family | Mean score | Eligibility right | Usual category |
|---|---|---|---|
| aliases | 95 | 100.0% | strong |
| ambiguous | 68 | 100.0% | good |
| gap | 96 | 100.0% | strong |
| good | 82 | 100.0% | good |
| irrelevant | 1 | 100.0% | limited |
| missing_gate | 76 | 100.0% | good |
| overlap | 83 | 100.0% | good |
| partial | 67 | 100.0% | partial |
| projects | 39 | 100.0% | partial |
| related | 79 | 100.0% | good |
| strong | 96 | 100.0% | strong |
| stuffed | 17 | 100.0% | limited |

| True eligibility | Found | Candidates |
|---|---|---|
| fail | fail | 16 |
| needs_review | needs_review | 24 |
| pass | pass | 56 |

| The match calls for | Category given | Candidates |
|---|---|---|
| strong | strong | 24 |
| good | good | 28 |
| good | partial | 4 |
| partial | good | 8 |
| partial | partial | 16 |
| limited | limited | 16 |

## Stability

Dev screened twice, on new jobs: top-10 overlap 1.00, Kendall's tau 1.00.

## Calibration, on dev only

- **Credits, for the ranking:** mentioned 0.35, project 0.7, related 0.3 (before: mentioned 0.35, project 0.7, related 0.3). Dev NDCG@10 1.000 → 1.000.
- **Thresholds, for the categories:** strong 90, good 70, partial 35 (before: strong 90, good 70, partial 35). Categories as the match calls for 87.5% → 87.5%.

| Credits (mentioned, project, related) | Dev NDCG@10 | Category agreement |
|---|---|---|
| 0.35, 0.7, 0.3 | 1.000 | 87.5% |
| 0.25, 0.7, 0.3 | 1.000 | 87.5% |
| 0.35, 0.7, 0.2 | 1.000 | 87.5% |
| 0.35, 0.7, 0.4 | 1.000 | 87.5% |
| 0.35, 0.8, 0.3 | 1.000 | 87.5% |
| 0.5, 0.7, 0.3 | 1.000 | 87.5% |
| 0.25, 0.7, 0.2 | 1.000 | 87.5% |
| 0.25, 0.7, 0.4 | 1.000 | 87.5% |

| Thresholds (strong, good, partial) | Category agreement |
|---|---|
| 90, 70, 35 | 87.5% |
| 90, 75, 35 | 85.4% |
| 85, 70, 35 | 83.3% |
| 90, 60, 35 | 83.3% |
| 90, 55, 35 | 83.3% |
| 90, 70, 40 | 81.2% |
| 85, 75, 35 | 81.2% |
| 90, 65, 35 | 79.2% |

## Test, once, with the settings dev chose

| Measure | Value |
|---|---|
| Candidates screened | 96 |
| NDCG@10 (mean of the jobs) | 1.000 |
| P@10 / R@10 (grade 2 and up) | 1.00 / 0.71 |
| Skill matches: precision / recall | 0.995 / 1.000 |
| Skill level right, of those found | 100.0% |
| Responsibilities: precision / recall | 0.925 / 1.000 |
| Eligibility accuracy | 100.0% |
| Evidence coverage (mean) / in review | 100.0% / 0.0% |
| Seconds per candidate: p50 / p95 / total | 0.21 / 0.35 / 22 |

| Job | NDCG@10 | P@10 | R@10 |
|---|---|---|---|
| backend | 1.000 | 1.00 | 0.71 |
| data | 1.000 | 1.00 | 0.71 |
| devops | 1.000 | 1.00 | 0.71 |
| frontend | 1.000 | 1.00 | 0.71 |

| Family | Mean score | Eligibility right | Usual category |
|---|---|---|---|
| aliases | 95 | 100.0% | strong |
| ambiguous | 68 | 100.0% | good |
| gap | 96 | 100.0% | strong |
| good | 82 | 100.0% | good |
| irrelevant | 1 | 100.0% | limited |
| missing_gate | 76 | 100.0% | good |
| overlap | 83 | 100.0% | good |
| partial | 67 | 100.0% | partial |
| projects | 39 | 100.0% | partial |
| related | 79 | 100.0% | good |
| strong | 96 | 100.0% | strong |
| stuffed | 17 | 100.0% | limited |

| True eligibility | Found | Candidates |
|---|---|---|
| fail | fail | 16 |
| needs_review | needs_review | 24 |
| pass | pass | 56 |

| The match calls for | Category given | Candidates |
|---|---|---|
| strong | strong | 24 |
| good | good | 28 |
| good | partial | 4 |
| partial | good | 8 |
| partial | partial | 16 |
| limited | limited | 16 |
