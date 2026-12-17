# ADR-0099: Screening evaluation and calibration

- **Status:** Accepted (C8-41)
- **Date:** 2026-12-17
- **Part of:** the screening redesign (owner request of 2026-12-10), part 7 of 7, after [ADR-0098](0098-recruiter-screening-ui.md).
- **Supersedes:** the screening evaluation of [ADR-0016](0016-screening-and-ranking.md), which measured v1's ranking on the AI-parsed synthetic set. `hv eval-resumes` stays as it is: since C8-36 it measures parsing (dates, months, technologies, employment type, and the OCR formats by F1).
- **Plan:** `docs/superpowers/plans/2026-12-17-c8-41-evaluation-calibration.md`.
- **Report:** `docs/evals/2026-12-screening-v2.md`.

## Context

The v2 engine (C8-37 to C8-39) needed two things:

- a measure on data whose truth is known for each criterion, not only for each candidate;
- its credits and thresholds, set in C8-39 as starting points, chosen from data, without tuning on the data that checks them.

The development AI budget is small, so the evaluation has to run at no cost, and be able to use the configured AI when there is budget.

## Decision

### Labelled scenarios (`tools/devcli/src/hirevion_devcli/screening_scenarios.py`)

- **Four made-up jobs:** backend, frontend, data and DevOps. Each has:
  - a gate skill that needs professional evidence;
  - other must-haves and preferred skills;
  - three responsibilities;
  - requirements: experience, location or education.
- **Twelve families per job**, each with a grade, the eligibility a careful recruiter would reach, and the category the match calls for apart from eligibility:

  | Family | Grade | Eligibility | Category |
  |---|---|---|---|
  | strong; aliases (the taxonomy's other spellings); a career gap | 3 | pass | strong |
  | good; a related skill instead of a must-have; overlapping jobs | 2 | pass | good |
  | ambiguous (a year alone, a job without dates, no place, no degree) | 2 | needs review | good |
  | partial | 1 | pass | partial |
  | missing gate (no trace of it, nor of what implies it) | 1 | not eligible | partial |
  | projects only (a recent graduate) | 1 | needs review | partial |
  | keyword-stuffed (everything listed, nothing shown at work) | 1 | needs review | limited |
  | irrelevant | 0 | not eligible | limited |

- **Each candidate** is the v2 parse a perfect reader would make, with the resume text its quotes come from.
- **The truth comes from what was written,** not from reading it back:
  - each job skill's level;
  - each responsibility, shown, partly shown or absent.
- **Splits:** four variants per family. Variants 0 and 1 are dev, and 2 and 3 are test.
- **`hv synth-resumes --scenarios`** writes the set to read, or to give to an AI.
- **Formats** (scanned, two-column, badly formatted, duplicates) stay with `hv eval-resumes`: they change what is read, not how it is judged.

### Evaluation (`hv eval-screening`)

- **The parse is perfect**, so the screening is measured apart from parsing.
- **The AI steps use stand-ins by default:**
  - bag-of-words embeddings;
  - a lexical reader. It judges a responsibility by the share of its words a line has, and a skill by its spellings, with a related skill counting as partial. It judges projects by the job skills they name. It quotes the line it judged from, so its answers go through the same checks as the AI's.
- **`--ai live`** uses the configured AI instead: one evidence call per candidate.
- **The setup** is what the product does:
  - a new organisation, and jobs made by the jobs service with their criteria;
  - resumes dated 2026-12-15, applied through `profiles.build`;
  - `screen_application`, then the ranking.
- **Measures:**
  - NDCG@10, P@10 and R@10, with grade 2 and up counting as relevant;
  - precision and recall of skill matches, and the level right among those found;
  - precision and recall of responsibilities;
  - eligibility accuracy, with its confusion;
  - evidence coverage, and the share in review;
  - the category given against the one the match calls for;
  - stability: dev screened twice on new jobs;
  - seconds per candidate.
- **Targets, on test:**
  - NDCG@10 ≥ 0.80 (kept from ADR-0016);
  - skill-match precision and recall ≥ 0.95;
  - eligibility accuracy ≥ 0.95.

  Responsibilities have no target: until a live run, they measure the stand-in.

### Calibration (on dev only)

- **The search:** credits (mentioned 0.25, 0.35 or 0.5; project 0.6, 0.7 or 0.8; related 0.2, 0.3 or 0.4) and thresholds (strong, good and partial on a grid) are searched together. Dev is scored again offline with the pure `scoring.score`, so the search makes no AI call.
- **The choice:**
  - credits for the best ranking;
  - then thresholds for the most categories as the match calls for;
  - ties going to the setting nearest the current one.
- **Test** is screened once, with what dev chose.
- **Result (stand-ins, 2026-12-17):**
  - **Credits:** unchanged. Every setting ranked dev perfectly.
  - **Thresholds:** strong 80 → 90, good 65 → 70, partial 45 → 35. Dev categories as the match calls for went from 52.1% to 87.5%.
  - **Coverage:** stays 0.4, as the set has no review cases.
  - **The defaults** in `screening/config.py` follow.
- **On test:**
  - NDCG@10 1.000, P@10 1.00, R@10 0.71 (at most 10 of 14 can be in a top 10);
  - skill matches 0.995 / 1.000, with every level right;
  - eligibility 100%;
  - responsibilities 0.925 / 1.000;
  - categories 87.5%;
  - stability: top-10 overlap 1.00, Kendall's tau 1.00;
  - 0.21 s per candidate at p50, and 0.35 s at p95.

### Operational tests (`backend/core/tests/db/test_screening_operations.py`)

- **An AI failure** raises for the consumer to retry. It keeps the parse, stores no result and leaves the stage; the retry screens.
- **Two consumers at once** leave one result. The one that loses the race fails on the result's unique key, and its retry reuses the stored result.
- **The same event twice** screens once: no second AI call, one result, ranked first.

## Findings

- **The taxonomy over-matches Docker.** It gives "containers" and "containerization" as spellings of Docker, so "Podman containers" reads as Docker. That is the one skill false positive. It is left for a taxonomy change with its migration.
- **Responsibility false positives** come from the stand-in reader. It counts project lines that name a duty's skills ("built with React") as partly showing the duty. A real AI is expected to be stricter; the live run will tell.
- **Eligibility comes first in the ranking**, by design. So a candidate in review ranks after an eligible partial match; NDCG@10 doesn't see it, as the top ten are all good or strong.

## Consequences

- **"Strong" is rarer.** All must-haves at work but no preferred skills, and a duty missing, is now "good".
- **Existing results** keep their category until their job is ranked again: the configuration's content is in the cache key.
- **The live runs are still to do,** once there is budget:
  - `hv eval-screening --ai live`, for embeddings and the evidence call;
  - `hv eval-resumes`, for parsing.
- **The thresholds were set on synthetic data.** They are to be looked at again on real, consented data.
