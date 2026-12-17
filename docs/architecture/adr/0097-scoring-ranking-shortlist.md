# ADR-0097: Scoring, ranking and the suggested shortlist

- **Status:** Accepted (C8-39)
- **Date:** 2026-12-17
- **Part of:** the screening redesign (owner request of 2026-12-10), part 5 of 7, after [ADR-0096](0096-hybrid-matching.md).
- **Supersedes:** the scoring of [ADR-0016](0016-screening-and-ranking.md):
  - the weighted v1 factors;
  - the one AI call that scored roles, projects, domain, education and location;
  - the knock-out switches.

  Blind screening and the cache stay.
- **Plan:** `docs/superpowers/plans/2026-12-17-c8-39-scoring-ranking-shortlist.md`.

## Context

C8-37 and C8-38 give each application its eligibility and a matching record: each skill with its evidence level, each judged criterion with checked quotes, and relevant months. Screening still scored with v1, made a second AI call, and ranked by score alone.

The owner's decisions apply:

- every score comes from evidence;
- the AI never sets it;
- nobody is rejected automatically;
- old scores stay readable until a job is ranked again.

## Decision

### Scoring (`screening/scoring.py`, version 2)

- **A skill's credit** (0 to 1):
  - **By evidence level:** at work 1.0, in an internship 0.85, in a project 0.7, only mentioned 0.35.
  - **Below the skill's minimum evidence:** capped at 0.5.
  - **Short of its years:** scaled by the share of years shown, never under half.
  - **Last used more than five years ago:** × 0.8.
  - **Caps:** a related skill counts at most 0.3, an implied one 0.25, a partial verdict 0.5.
  - **A judged skill** counts by the level of the passages its verdict cites.
  - **A soft skill nobody could judge** is left out of the means, not counted as missing.
- **Categories** (0 to 1), with the owner's starting weights:

  | Category | Weight | Score |
  |---|---|---|
  | must-have | 35 | Weighted mean (weights 1 to 5) of the required skills' credits |
  | experience | 25 | 0.8 × relevant months against the minimum (a year when none is set) + 0.2 × title similarity (cosine 0.2 to 0.8 mapped to 0 to 1); × 0.9 when seniority is below the job's |
  | responsibilities | 15 | Responsibilities and domain: 1 for a match, 0.5 for a partial, 0 otherwise |
  | projects | 10 | The projects verdict (1 or 0.5) × context (professional 1.0, academic or personal 0.85); with no projects, the responsibilities stand in |
  | education | 10 | The eligibility check's education items: pass 1, review 0.5, unknown or fail 0 |
  | preferred | 5 | Weighted mean of the preferred skills × the must-have score, so they never make up for must-haves |

- **A category with nothing to judge is left out** (no preferred skills, no responsibilities, no education requirement), and the others' weights scale up. The plan's "education 1 when none is asked" would have added 10 points to everyone and made the thresholds mean less.
- **Score** = round(Σ weight × score / Σ weight of the categories that apply × 100). Each category keeps its score, weight, contribution in points, and whether it applied; the contributions add up to the score.
- **Evidence coverage** is the share of must-haves, responsibilities and the projects criterion that could be judged (match, partial or no match). **Required coverage** is the share of must-haves shown.
- **Match category:**
  - strong at 80 or more, good at 65, partial at 45, limited below;
  - review when the resume couldn't be read, or when coverage is under 0.4. "Review" means the system couldn't tell, not that the candidate is weak: a missing skill is judged, and counts against them.
- **What a recruiter reads** (`summary_lines`, no AI):
  - strengths: skills used at work, responsibilities shown, relevant experience;
  - concerns: skills only listed, related skills only, flagged verdicts, seniority below;
  - missing: required skills absent, responsibilities not shown.

### Configuration scheme 2 (`screening/config.py`)

- **What it holds:**
  - the six weights (whole numbers adding up to 100);
  - the evidence credits (0 to 1, with work ≥ internship ≥ project ≥ mention);
  - the thresholds (strong > good > partial, plus coverage);
  - the gate-skill policy (`not_eligible`, `review` or `flag`; C8-37 counted every gate skill as `not_eligible`);
  - blind.
- **Saving:** credits, thresholds and policies change only the keys sent. Validation errors name the field.
- **Versioning:** as before, and a change re-scores only when someone ranks again: the configuration's content is in the cache key.
- **The knock-out switches go.** They were inert since C8-37.
- **Saved v1 weights** named factors that no longer exist, so migration 0041 resets them to the defaults.

### Screening (`screening/engine.py`)

1. Eligibility, with the configured gate policy.
2. `match_application`: one evidence call, the only AI call.
3. Scoring.

- **v1 is removed:** its assessment call, its prompt and `factors.py`. The protected-word filter moves to `screening/protected.py`, with its tests.
- **A v2 result keeps:**
  - `scoring_version` 2, the matching record (`criteria`), `categories`, `match_category`;
  - the months, the coverages, the must-have and responsibilities scores the ranking sorts by;
  - `warnings` and `versions` (job, configuration, parser, intelligence, eligibility, matching, evidence prompt, scoring, embedding model, blind rules).
- **For the screens until C8-40:** `skill_match` and `experience` in a v2 form, deterministic strengths, concerns and missing, and knock-outs from the failed gates. `factors` is empty.
- **The cache key** names the matching, evidence, eligibility and scoring versions. A v1 result is never reused, so ranking a job again re-scores it.
- **Inputs changing mid-run** (the resume or the job's version) raise `InputsChanged` and the consumer tries again.

### Ranking (`screening/runner.py`)

- **Order:**
  1. the bucket, from the effective eligibility (verifications included): eligible, then review, then not eligible (a result made before C8-37 counts as eligible);
  2. score, must-have score, relevant months, semantic similarity;
  3. who applied first, then the id.
- **`applications.bucket`** is kept by every re-rank.
- **Verifying or clearing a requirement re-ranks the job:** order and buckets only, no AI. Screening one candidate re-scores only that one.

### API

- **`GET /jobs/{id}/screening-results` gains:**
  - `bucket`, `category` and `suggested` filters;
  - `sort` (`rank`, `score`, `must_have`, `relevant_experience`, `responsibilities`, `required_coverage`), each highest first, then by rank, with a keyset cursor per order.
- **Each row gains:** bucket, match category, scoring version, relevant and total months, top skills (must-haves shown, strongest first), gaps (failed gates and missing must-haves) and `suggested`.
- **The suggested shortlist** is eligible and strong or good. It is only a flag; shortlisting stays the recruiter's action, with the usual override rules.
- **`GET /applications/{id}/screening`** returns the v2 fields.
- **The summary gains** counts per bucket and category, and the suggested count.
- **The configuration** is scheme 2.
- **The export** gains Category and Relevant experience (months), and moves Eligibility forward.

## Consequences

- Scores are lower and more honest than v1's. A skill only listed earns about a third of one shown at work, and a candidate with a sparse resume is "review", not "limited". C8-41 calibrates the credits and thresholds on labelled data.
- One AI call per application, as before. It judges with checked evidence instead of scoring.
- The current Ranking tab keeps working on the v2 fields it already reads; C8-40 redesigns it around buckets, categories and evidence.
- `hv eval-screening` runs on v2 unchanged and names the evidence prompt and scoring version in its report.
