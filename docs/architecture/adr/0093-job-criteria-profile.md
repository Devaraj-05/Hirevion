# ADR-0093: A job's matching criteria profile

- **Status:** Accepted (C8-35)
- **Date:** 2026-12-10
- **Part of:** the screening redesign (owner request of 2026-12-10). It runs in seven parts, C8-35 to C8-41; this is the first.
- **Amends:**
  - ADR-0015: the JD extraction goes to v2.
  - ADR-0016: screening's skills gain settings, and requirements are added.
- **Plan:** `docs/superpowers/plans/2026-12-10-c8-35-job-criteria-profile.md`.

## Context

The owner wants enterprise-grade screening (Workday, SuccessFactors, Oracle, Greenhouse, Eightfold): evidence-based, configurable and explainable. Screening needs a structured, versioned profile of what the job asks for, which it didn't have:

- **v1 extraction** gave required and preferred skills, an experience range, responsibilities, qualifications, domain, location and work model.
- **Nothing told apart** a gate ("must be authorised to work in India") from an ordinary requirement, a soft skill from a technical one, or a certification from free text.
- **Recruiters couldn't say** how much a skill weighs, what evidence it needs, or which alternatives they accept.

## Decision

### Extraction v2 (`documents/jd.py`, `jd-extract-v2`)

- **The schema adds:**
  - alternative titles;
  - industry;
  - seniority, with its quote;
  - employment type;
  - soft skills (must-have or preferred);
  - education (level and fields);
  - certifications;
  - eligibility conditions (work authorisation, location, relocation, language, travel, shift, other);
  - the experience quote.

  Every new field is optional, so v1 answers and stored v1 extractions still read.
- **Checks:** every new item must quote the description, or it's dropped and counted, as in v1. Seniority without a verified quote is dropped.
- **Rules the model can't overrule:**
  - **Preferred sections:** an item quoted from a "nice to have / preferred" section is preferred. A required skill quoted there moves to the preferred skills.
  - **Gates:** an item is a gate (`mandatory`) only when it's a must-have **and** its line has explicit requirement wording (must, mandatory, required, essential, minimum, at least, compulsory, need(s) to, only candidates/applicants). Not every sentence is a requirement. The gate fields are hidden from the model's schema (`SkipJsonSchema`), so it's never asked.

### The criteria (migration 0037)

- **`job_skills` gains:**
  - `kind`: technical or soft;
  - `weight`: 1–5 within its category;
  - `mandatory`: a gate;
  - `min_evidence`: any, project or professional;
  - `alternatives`: taxonomy spellings, only those a recruiter configured;
  - `quote` and `origin`: jd or recruiter.
- **New `job_requirements`:** the job and position as the key, `kind`, `statement`, `rule` (`jsonb`), `mandatory`, `on_fail`, `if_absent`, `quote` and `origin`. RLS and grants are as for `job_skills`.
  - **`rule` is checked per kind:**
    - education: `level`, `fields`;
    - certification: `name`;
    - location: `places`;
    - work authorisation: `country`;
    - language: `language`, `level`;
    - custom: `topic`;
    - experience and relocation: nothing. Experience reads the job's `experience_min`, so there is one number, and a job has at most one experience requirement.
  - **`on_fail`** is `not_eligible` by default (owner, 2026-12-10: a Not eligible list that a recruiter confirms; never rejected automatically), or `review` or `flag`.
  - **`if_absent`** is `review` by default, or `fail`. Missing information is not a failure unless a recruiter says so.
- **`jobs` gains** `alternative_titles`, `seniority` and `industry`.
- **Versioning:** every change writes a version, whose snapshot holds the skills' settings and the requirements. A JD or criteria change therefore never rewrites the criteria an existing result was scored on; results name the job version.

### The service and API

- **`SkillInput`'s new settings default to `None`, meaning "keep":** the Edit details sheet and the description review form send only names and importance, and the skill keeps its weight, gate, evidence level, alternatives and quote. A new skill gets the defaults.
- **Applying a reviewed description** fills in what the review form doesn't carry, from the description itself: the requirements, the role's fields, each skill's quote and gate, and its soft skills. A technical skill the recruiter removed stays removed.
- **An imported draft** fills in all of it.
- **New routes:**
  - `GET /api/v1/jobs/{id}/criteria` needs `jobs.view`.
  - `PUT /api/v1/jobs/{id}/criteria` needs `jobs.create`. It replaces the skills and requirements, plus the other fields sent, writes a version `criteria`, and is audited as `job.criteria.updated`.
  - Both are scoped like every job route: a recruiter limited to their own jobs gets 404 elsewhere.
- **The job detail** returns the requirements and the new skill fields too.

## Consequences

- C8-36 to C8-39 have a structured, versioned target to match against: gates for eligibility, weights and evidence levels for scoring, alternatives for matching.
- Screening still runs v1 until C8-38 and C8-39. The new settings are stored and versioned, not used yet.
- **No criteria editor in the web app yet** (that's C8-40). The API and the extraction fill them in, and the existing screens keep working (their edits keep the settings).
