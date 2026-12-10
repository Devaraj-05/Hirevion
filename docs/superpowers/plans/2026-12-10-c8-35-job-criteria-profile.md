# C8-35: the job criteria profile (JD intelligence)

The first of seven parts of the screening redesign (owner request of 2026-12-10). The master plan is `C:\Users\devar\.claude\plans\review-the-complete-prd-async-pnueli.md`, and its ADR is ADR-0093.

**Goal:** turn a job description into a reviewable, versioned profile of matching criteria:

- skills with a kind, a weight, a gate, a minimum evidence level and alternatives;
- typed requirements with a policy for when they fail or are missing;
- the role's alternative titles, industry, seniority and employment type.

Screening keeps using the v1 engine until C8-38 and C8-39. This part only gathers and stores the criteria, and versions them with the job.

## Steps (TDD: each test written failing first)

1. **Extraction `jd-extract-v2`** (`documents/jd.py`, `documents/prompts/jd-extract-v2.md`).
   - **The schema adds:**
     - `alternative_titles`;
     - `industry`;
     - `seniority` with its quote;
     - `employment_type`;
     - `soft_skills` (each must-have or preferred);
     - `education` (level and fields);
     - `certifications`;
     - `eligibility` (work authorisation, location, relocation, language, travel, shift or other);
     - `experience_quote`.

     Every new field is optional, so a v1-shaped answer still validates.
   - **Checks:**
     - every new item's quote must be in the text and tied to its values (`documents/quotes.verified`), or it's dropped and counted;
     - seniority without a verified quote is dropped.
   - **Classification:**
     - an item quoted from a "nice to have / preferred" section is preferred, whatever the model said;
     - a required skill quoted there moves to the preferred skills;
     - an item is a gate (`mandatory`) only when it's a must-have **and** its quote has explicit requirement wording (must, mandatory, required, essential, minimum, at least, compulsory, need(s) to, only candidates/applicants).
   - **Tests** (`core/tests/test_jd_criteria.py`, fake LLM): the override, the cues, the dropped items, v1 compatibility.
2. **Schema** (migration 0037 and the models):
   - **`job_skills` gains:** `kind`, `weight`, `mandatory`, `min_evidence`, `alternatives`, `quote` and `origin`.
   - **New `job_requirements`:** `job_id` and `position` as the key; `kind`, `statement`, `rule` (`jsonb`), `mandatory`, `on_fail`, `if_absent`, `quote` and `origin`. RLS and grants are like `job_skills` (SELECT, INSERT, DELETE).
   - **`jobs` gains:** `alternative_titles`, `seniority` and `industry`.
   - **Guard:** `test_models_match_migrations` keeps them in line; the migration is run down and up once on a scratch database.
3. **Service** (`jobs/jobs.py`).
   - **`SkillInput`'s new fields default to `None`, which means "keep":** an edit that doesn't send them (the Edit details sheet, the description review form) keeps what the skill had. A new skill gets the defaults.
   - **`RequirementInput`** is checked per kind (`rule` keys and types, one experience requirement at most, limits).
   - **`JobChanges` gains** `alternative_titles`, `seniority`, `industry` and `requirements`. The snapshot holds the skills' new fields and the requirements.
   - **`jd_changes` maps the v2 extraction:**
     - technical and soft skills with their quotes and `origin="jd"`;
     - the experience minimum becomes an `experience` requirement, a gate only with requirement wording;
     - education, certifications and eligibility become requirements; travel, shift and other become `custom`.
   - **`apply_jd` merges what the review form doesn't carry:** the requirements, the job fields, the soft skills and each skill's quote.
   - **`update_criteria`** writes a version `criteria` and audits `job.criteria.updated`.
   - **Tests** (`core/tests/db/test_job_criteria.py`): the round trip with the snapshot and the audit, every validation, the "keep" behaviour, the `apply_jd` merge, `fill_imported_job` with v2.
4. **API** (`hirevion_api/jobs`).
   - **`SkillBody`** gets the new optional fields; `SkillResponse` and `JobResponse` gain the criteria.
   - **New routes:** `GET /api/v1/jobs/{id}/criteria` (`jobs.view`) and `PUT …/criteria` (`jobs.create`), with `CriteriaBody` and `JobCriteria`.
   - **Authorization-matrix rows**, and the OpenAPI client regenerated.
   - **Tests:** the round trip, versions, 422s, the hiring manager's 403, another recruiter's 404.
5. **Web:** type and fixture changes only. The criteria editor is C8-40.
6. **Docs:** ADR-0093, the STATUS row C8-35, PENDING items 35 to 41.

## Out of scope here

Resume parse v2, the taxonomy and ESCO (C8-36); eligibility (C8-37); matching (C8-38); scoring (C8-39); the UI (C8-40); evaluation (C8-41).
