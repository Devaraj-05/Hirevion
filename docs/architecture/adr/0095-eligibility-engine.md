# ADR-0095: The eligibility engine

- **Status:** Accepted (C8-37)
- **Date:** 2026-12-17
- **Part of:** the screening redesign (owner request of 2026-12-10), part 3 of 7, after [ADR-0094](0094-resume-intelligence.md).
- **Amends:** [ADR-0016](0016-screening-and-ranking.md). A result's knock-outs are now its failed gates; the configuration's two knock-out switches no longer add any.
- **Plan:** `docs/superpowers/plans/2026-12-17-c8-37-eligibility-engine.md`.

## Context

Since C8-35 a job has typed requirements (education, certification, experience, location, work authorisation, language, relocation, custom), each with:

- `mandatory`: whether it's a gate;
- `on_fail`: `not_eligible`, `review` or `flag`;
- `if_absent`: `review` or `fail`.

Gate skills have a minimum evidence level, a minimum number of years and accepted alternatives. Since C8-36 each resume has its months of experience and a skill evidence index.

Nothing checked one against the other yet. The v1 knock-outs were two switches:

- any missing required skill;
- too few stated years.

They flagged most candidates and explained little.

The owner decided on 2026-12-10 that a failed mandatory requirement puts the candidate on a Not eligible list, with the reason. Nobody is rejected automatically: a recruiter confirms.

## Decision

### The engine (`screening/eligibility.py`, version 1)

It is deterministic: no AI and no database. It reads the job's criteria and what the resume says (the parsed profile, its intelligence and its text). Each requirement, and each gate skill, gets an item with:

- the status;
- a stable `code` for why;
- the reason in words;
- the resume's own words (`quote`);
- the policy (`mandatory`, `on_fail`, `if_absent`).

**Statuses:**

| Status | Meaning |
|---|---|
| `pass` | The resume shows it. |
| `fail` | The resume shows it isn't met, or it says nothing and the requirement's `if_absent` is `fail`. |
| `needs_review` | The resume says something that doesn't settle it. |
| `unknown` | The resume says nothing, and `if_absent` is `review`. |

A resume that couldn't be read gives `unknown` everywhere, never `fail`.

**Checks:**

| Kind | Passes | Needs review | Fails |
|---|---|---|---|
| Experience | Professional months, at their least, reach the job's minimum | The uncertainty range straddles the minimum; a job has no dates; the stated total is above the dated one; a total is stated but no job is listed | The dated professional months, at their most, are below the minimum (internships are named but don't count) |
| Education | A degree at the level and in a field asked, finished. The level is read from the degree ("B.Tech", "M.Sc.") when the parse didn't say; abbreviations (CSE, IT, ECE) are understood | Another field; a degree still in progress (by status, "pursuing", or an end after the upload); an unclear level; a lower level when the job says "or equivalent" | A lower level |
| Certification | The same name, its acronym, or the issuer's acronym (CKA, PMP, AWS) | A similar certification (more than half its words) | Only by `if_absent` |
| Location | A remote job with no places named; the same place under any spelling (Bangalore is Bengaluru); a city in the country asked; willing to relocate | Elsewhere; more than one place | Only by `if_absent` |
| Relocation | Already in the job's place; a stated willingness | A refusal ("not willing to relocate", "Relocation: No") | Only by `if_absent` |
| Work authorisation | Only an explicit statement of a right to work ("authorised to work in", "right to work in", "work permit"), in the country asked when one is named in the rule or the statement | Any visa, sponsorship or residence wording; a right to work stated for another country | Only by `if_absent` |
| Language | Listed at the level asked (CEFR levels and words such as fluent or native, compared); listed when no level is asked. The language and level are read from the statement when the rule doesn't name them | Listed without a level, or at a lower one | Only by `if_absent` |
| Custom | Travel or shift willingness stated, for those topics | A refusal | Only by `if_absent`. Anything else waits for a recruiter: these are the knock-out questions, as there's no application form |
| Gate skill | Found at the minimum evidence level or better (professional, internship, project, mentioned), for the minimum years (dated use at work or the years the skills list states), or an alternative the job accepts | Weaker evidence than asked; fewer years; only a related skill (curated implies, related or broader); named in the text but not as a skill used | Not on the resume. A soft skill is `unknown` instead: a recruiter judges it |

Nothing is inferred from a name, a nationality or a citizenship. "Nationality: Indian" says nothing about a right to work in India. The place list (`screening/places.py`) is small and only ever turns a review into a pass, never into a failure.

**Overall:**

1. `fail` (Not eligible) when a gate with `on_fail = not_eligible` fails;
2. otherwise `needs_review` when any other gate isn't `pass`;
3. otherwise `pass`.

A `flag` gate never changes it, and a requirement that isn't a gate is shown but never counts. The stage never changes. Gate skills have no policy of their own until scheme 2 (C8-39): they count as `not_eligible`, and as `fail` when absent.

**Keys:** each item's key is a hash of what it checks:

- for a requirement: its kind, statement and rule, plus the job's minimum for experience, and the job's place and work model for location and relocation;
- for a gate skill: its name, evidence level, years and alternatives.

The policy isn't part of the key. A repeated requirement is checked once.

### Storage (migration 0039)

- **`screening_results.eligibility`** (`jsonb`) holds the items and the overall as the resume showed them. It is null for results made before C8-37, which stay as they were until the job is ranked again (owner decision 4).
- **Knock-outs:** a result's `knockouts` are its failed gates (`label: reason`). The configuration's knock-out switches are still saved and returned, and scheme 2 replaces them in C8-39.
- **Reuse:** a result made before this version that is reused (the same resume, job version, configuration and model) gains its eligibility and knock-outs without an AI call. The app role may update only these two columns of a result; the score and its evidence stay as they were made.
- **New `requirement_verifications`:**
  - columns: application, key, status (`pass` or `fail`), reason, and who verified it;
  - one row per application and key;
  - RLS like every tenant table.

### Verification (`screening/verification.py`)

- **What it is:** a recruiter's word on any item, met or not, with a reason. It is kept apart from the result, which never changes, so it holds when the candidate is screened again, until what the item checks changes.
- **Setting one** is upserted (one per application and key, even when two recruiters verify at once) and audited as `screening.requirement_verified`, with the previous verification and the assessed status. **Clearing one** is audited as `screening.requirement_cleared`.
- **What the recruiter sees:** each item with `assessed` (what the resume showed), `status` (the verification's, when there is one) and `verification`. The overall and the knock-outs are worked out again from them, with no AI and no reading of the resume.

### API

- **`GET /applications/{id}/screening`:** `result.eligibility` is the recruiter's view (null before C8-37), and `knockouts` follow it.
- **`GET /jobs/{id}/screening-results`:** each row gains `eligibility` (the overall), and its `knockouts` follow it.
- **`POST /applications/{id}/screening/requirements/{key}`** (`{status, reason}`) and **`DELETE`** on the same path:
  - permission: `candidates.manage`;
  - scope: like the application's other routes, so out of reach looks like missing;
  - a key the result doesn't have gives 404 `requirement-not-found`;
  - both return the recruiter's view.
- **The export** gains an Eligibility column (Eligible, Needs review, Not eligible), and its knock-outs follow the verifications.

## Consequences

- C8-38 matches skills against the same evidence index, and C8-39 adds the buckets from the overall status: eligible, review, and not eligible. Re-ranking will then follow a verification, with no AI.
- A requirement that nothing on a resume can show (a custom one, an unnamed language) stays `unknown` until a recruiter verifies it. A recruiter who sets its `if_absent` to `fail` makes everyone Not eligible until verified: that is the policy they chose.
- The text checks (relocation, travel, shifts, the right to work) read whole statements with simple negation. A refusal anywhere turns a willingness into a review, so a mistake errs towards a person looking.
- The place list covers the owner's market (major Indian cities, a few global ones) and is easy to extend. A place it doesn't know is reviewed, never failed.
