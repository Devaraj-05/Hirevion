# C8-39: scoring, ranking and shortlist

The fifth of seven parts of the screening redesign. The master plan is `C:\Users\devar\.claude\plans\review-the-complete-prd-async-pnueli.md`, and the ADR is ADR-0097.

**Goal:** screening becomes the v2 engine end to end:

1. eligibility (C8-37);
2. matching (C8-38);
3. a deterministic score built from evidence-backed credits, with every category's score, weight and contribution kept;
4. ranking in buckets (eligible, review, not eligible);
5. a suggested shortlist that stays a suggestion.

v1 results stay readable, labelled `scoring_version 1`, until the job is ranked again.

## Steps (TDD: each test written failing first)

1. **Scoring** (`screening/scoring.py`, pure):
   - **Each skill's credit** (0 to 1):
     - from its evidence level (professional 1.0, internship 0.85, project 0.7, mentioned 0.35);
     - capped at 0.5 below its minimum evidence, and scaled by the share of its years (never under half);
     - × 0.8 when last used more than 60 months ago;
     - a related skill counts at most 0.3, and an implied one at most 0.25;
     - an LLM `partial` counts at most 0.5.
   - **Categories:**
     - must-have: the weighted mean of the required skills;
     - preferred: their weighted mean × the must-have score;
     - experience: relevant months against the minimum (a year when none is set), blended 80/20 with title similarity, × 0.9 when seniority is below the job's;
     - responsibilities: responsibilities and domain, 1 for a match and 0.5 for a partial;
     - projects: the projects verdict, with professional projects weighing more; the responsibilities stand in when the resume has none;
     - education: the eligibility check's education items.
   - **The total:** a category with nothing to judge is left out and the weights scale up. Score = 100 × Σ weight × score / Σ weight.
   - **Also kept:**
     - evidence coverage: the share of must-haves and responsibilities with evidence;
     - the match category: strong ≥ 80, good ≥ 65, partial ≥ 45, else limited; `review` when coverage is below 0.4.
2. **Configuration scheme 2** (`screening/config.py`):
   - weights for the six categories, evidence credits, thresholds, and the gate-skill policy (`not_eligible`, `review`, `flag`), with blind as before;
   - validated and versioned; the knock-out switches go.
3. **Migration 0041:**
   - **`screening_results` gains:**
     - `scoring_version`, `criteria` (the matching record), `categories`, `match_category`;
     - `relevant_months`, `total_months`, `evidence_coverage`, `required_coverage`, `must_have_score`, `responsibilities_score`;
     - `warnings`, `versions`.
   - **`applications` gains** `bucket`.
   - **`screening_configs`:** gains `credits`, `thresholds` and `policies`, loses `knockouts`, and its v1 weights reset to the v2 defaults.
4. **Screening** (`screening/engine.py`):
   - **v2 replaces the v1 call:** eligibility, then `match_application` (one evidence call), then scoring;
   - **what each result holds:**
     - the v2 fields;
     - `skill_match` and `experience` in a v2 form;
     - deterministic strengths, concerns and missing;
     - the failed gates as knock-outs;
   - **the cache key** names the matching, evidence and scoring versions;
   - the v1 assessment, its prompt and `factors.py` are removed.
5. **Ranking** (`screening/runner.py`):
   - **order:** buckets from the effective eligibility (verifications included), then score, must-have score, relevant months, cosine, who applied first;
   - **`applications.bucket`** is kept;
   - **a verification or its clearing** re-ranks the job, with no AI.
6. **API:**
   - **`screening-results`:**
     - `bucket`, `category` and `suggested` filters;
     - `sort` by rank, score, must-have, relevant experience, responsibilities or required coverage, with keyset pagination;
     - rows gain bucket, category, months, top skills, gaps and `suggested`.
   - **The result detail** gains the v2 fields.
   - **The summary** gains the counts per bucket and category.
   - **The configuration** takes scheme 2.
   - **The export:** category and relevant months.
   - The OpenAPI document and client are regenerated.
7. **Docs:** ADR-0097, the runbook, STATUS and PENDING.

## Tests

- `core/tests/test_scoring.py`: credits, each category, leaving a category out, thresholds, review on low coverage, contributions adding up to the score.
- `core/tests/db/test_screening_config.py`: scheme 2 validation and inheritance.
- `core/tests/db/test_screening_engine.py` and `test_screening_review.py`, ported to v2:
  - the score and its categories, kept with the criteria;
  - reuse without AI, and a new configuration making a new result;
  - inputs changing mid-run;
  - blind passages;
  - the fixed order of ties.
- `core/tests/db/test_screening_workflow.py`: buckets and ranks; a verification re-ranks.
- `api/tests/test_screening_api.py`: configuration scheme 2; filters, sorts, suggested; the summary; the export; the golden path.
