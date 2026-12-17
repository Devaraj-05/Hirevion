# C8-41: evaluation and calibration

The last of seven parts of the screening redesign. The master plan is `C:\Users\devar\.claude\plans\review-the-complete-prd-async-pnueli.md`, and the ADR is ADR-0099.

**Goal:** measure the v2 screening (C8-37 to C8-39) on labelled scenarios, set its thresholds and credits from a dev split only, check them once on a test split, and guard the operations the consumer depends on.

**Already in place:** `hv eval-resumes` (C8-36) measures parsing against the AI. It reports:

- dates;
- the error in professional months;
- technologies and employment type, as precision and recall;
- F1 by file format, with the scanned and image formats read by OCR.

This part adds the screening side.

## Steps (TDD: each test written failing first)

1. **Scenarios** (`tools/devcli/src/hirevion_devcli/screening_scenarios.py`):
   - **Four made-up jobs:** backend, frontend, data and DevOps. Each has:
     - a gate skill that needs professional evidence;
     - other must-haves, and preferred skills;
     - three responsibilities;
     - eligibility requirements (experience, location or education).
   - **Twelve families per job:**
     - **Grade 3:** strong, aliases (the taxonomy's other spellings), and a career gap.
     - **Grade 2:** good, a related skill instead of a must-have, overlapping jobs, and ambiguous dates and data.
     - **Grade 1:** partial, a missing gate, keyword-stuffed, and projects only.
     - **Grade 0:** irrelevant.
   - **What each candidate holds:**
     - the parse a perfect reader would make;
     - the resume text its quotes come from;
     - the true level of each job skill;
     - each responsibility, covered or not;
     - the eligibility a careful recruiter would reach;
     - the relevance grade.
   - **Splits:** four variants per family; variants 0 and 1 are dev, and 2 and 3 are test.
   - **`hv synth-resumes --scenarios`** writes the set to `tools/devcli/.cache/scenarios`.
2. **Measures** (`screening_eval.py`, pure):
   - precision and recall of skill matches, overall and per job, with the level right among those found;
   - precision and recall of responsibilities;
   - eligibility accuracy, with its confusion;
   - NDCG@10, P@K and R@K (grade 2 and up counts as relevant);
   - evidence coverage, and the share in review;
   - the category against the grade;
   - ranking stability between two runs: top-10 overlap and Kendall's tau;
   - latency: p50, p95 and the total.
3. **Runner** (`hv eval-screening`):
   - **The setup:** an evaluation organisation; the scenario jobs with their criteria; one document per candidate, holding the true parse (dated, so months are stable); candidates and applications made as the pipeline makes them (`profiles.build`).
   - **Each pass:** every application is screened with `screen_application`, then the job is re-ranked.
   - **The AI steps** use stand-ins unless `--ai live` is given:
     - bag-of-words embeddings;
     - a lexical reader that judges each criterion from the passages offered, quoting them.

     With `--ai live`, they use the configured AI.
   - **A second pass** on new jobs measures stability.
4. **Calibration** (on dev only):
   - **Credits:** dev is re-scored offline with the pure `scoring.score` for each credit setting in a small grid, and ranked bucket first. The setting with the best NDCG@10 is kept, its ties going to the one nearest the current defaults.
   - **Thresholds:** chosen next, for the best match between category and grade.
   - **Then:** the test split is screened once with the chosen settings.
   - **Kept in code:** the defaults in `screening/config.py` follow dev's choice.
5. **Report:** `docs/evals/2026-12-screening-v2.md` holds dev before calibration, the calibration table, test after, per family, stability and latency. It names the stand-ins.
6. **Operational tests** (`backend/core/tests/db/test_screening_operations.py`):
   - an AI failure keeps the parse, and the retry screens;
   - two consumers at once leave one result, the loser's retry reusing it;
   - the same event twice screens once.
7. **Docs:** ADR-0099, the runbook, STATUS, and PENDING item 41.
