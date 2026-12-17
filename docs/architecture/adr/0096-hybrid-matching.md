# ADR-0096: The hybrid matching engine

- **Status:** Accepted (C8-38)
- **Date:** 2026-12-17
- **Part of:** the screening redesign (owner request of 2026-12-10), part 4 of 7, after [ADR-0095](0095-eligibility-engine.md).
- **Plan:** `docs/superpowers/plans/2026-12-17-c8-38-hybrid-matching.md`.

## Context

v1 matched skills as "listed equals matched, wherever it appears". One AI call scored roles, projects and domain in a single number per factor, and one whole-document embedding per resume served only as a tie-break.

Since C8-36 each resume has an evidence index (each skill once, with its level: professional, internship, project or mentioned) and its experience in months. Since C8-35 each job has typed criteria. The plan asks for matching that is deterministic wherever rules can decide, and semantic plus a constrained LLM where they can't, with every claim backed by checked evidence.

## Decision

### Passages and retrieval (`screening/passages.py`, migration 0040)

- **A resume** is cut into its summary, one passage per job and one per project, in its own words: the quotes the parse verified, never the parse's paraphrase. A quote checked against a passage is therefore checked against the resume. A job's ordinal is its place in the profile, as the intelligence numbers it.
- **A job version** is cut into its title (with its other titles), each responsibility, each skill (with the description's words) and its domain and industry.
- **`document_passages`:**
  - columns: the owner (a document, or a job and its version, never both), kind, ordinal, text, page, section, `vector(1536)`, and the embedding model;
  - one passage per owner, kind and ordinal;
  - RLS; the app may select, insert and delete.
- **Embedding:**
  - **A resume's passages** are embedded as passages (`resume.passages`) by the documents consumer once the parse is saved. A failure is logged and leaves the parse as it is.
  - **A reused copy** takes its original's passages, with no AI call.
  - **A job version's passages** are embedded as queries (`job.passages`) the first time it is matched.
  - **Another model:** only passages of one embedding model are compared. When the two sides' models differ, the provider has moved on, so the job's passages (fewer) are embedded again, then the resume's if they still differ.
- **Retrieval** is one pgvector query: for each of the job version's passages, the `k` (3) closest resume passages by cosine, with their similarity. It proposes evidence; it never proves it.

### Skills by rules (`screening/matching.py`)

- **The match:**
  - `direct`: the same skill (its name, an alias or its taxonomy id);
  - `alternative`: one the job accepts in its place;
  - `related`: a taxonomy relation (`implies`, `related`, `broader`, curated and ESCO, read from `skill_relations`). It is kept apart, as a weaker match, never taken for the skill itself;
  - `none`.
- **One record per skill**, however often the resume writes it, with:
  - its evidence level, months and last use;
  - whether the evidence level and years meet what the skill asks;
  - the professional jobs that show it, and up to three occurrences.
- **Status:** a direct or alternative match is final: `match`, or `partial` when its evidence or years fall short. These are the direct skill matches that stay deterministic.
- **What rules don't settle** goes to the LLM, with the deterministic finding kept beside the verdict:
  - a related skill (`partial` until judged);
  - a missing technical skill (`no_match` until judged);
  - a soft skill (`unknown`).

  The verdict replaces the status unless it is `unknown`.

### The evidence evaluation (`screening/evidence.py`, `screening-evidence-v1`)

- **The call:** one per application, purpose `screening.evidence`, strong tier.
- **The criteria:**
  - each responsibility (up to 20);
  - the projects (the resume's project passages);
  - the domain;
  - the seniority (with the passages closest to the title);
  - the skills rules didn't settle (up to 20).
- **The passages:** only those retrieval proposed, each fenced as data. They are blinded with the candidate's names when the job screens blind.
- **The reply per criterion:** `match`, `partial`, `no_match` or `unknown`; up to three quotes, each with the passage it is copied from; reasoning of at most 200 characters; confidence.
- **Checks:**
  - **Citations:** a passage that wasn't sent, or a quote not inside its passage, is dropped and recorded as a warning.
  - **Unsupported:** a `match` or `partial` with no checked evidence becomes `unknown` and is marked for review.
  - **Contradiction:** quotes given with `unknown` contradict it, and are flagged for review. Quotes with `no_match` are allowed, since they show what the resume does instead.
  - **Inferred:** a skill `match` whose quotes don't name the skill (or an accepted alternative) is only `partial`.
  - **Evidence level:** it comes from the cited passages (a job's professional or internship, a project's, a summary's mentioned), never from the model.
  - **Protected words:** reasoning that speaks of who someone is rather than their work is dropped (the v1 filter, now `assess.about_the_person`).
- **Contradictions found when the verdicts are combined:**
  - a skill the LLM calls `no_match` although a passage it was sent names it;
  - a seniority `match` two levels or more above what the titles and years show.
- **No call** when there is nothing to judge, or nothing to judge it from.

### Experience relevance

- **Relevant months:** the merged months of the professional jobs that show a must-have skill at work, or that a matched or partial responsibility cites. Overlaps count once.
- **Also recorded:**
  - the total professional months;
  - the last relevant month and the months since it;
  - each job's cosine to the job's title;
  - seniority: from the latest job's title (intern, junior, senior, lead, manager, principal, executive), else from professional years (under 2 junior, under 5 mid, under 10 senior, then lead). It is aligned, below or above the job's.

### `match_application`

1. It reads the application's resume: its own, or the one the person's record was read from. A resume never read gives `resume-unread` with no AI call.
2. It embeds what's missing, never inside a transaction.
3. It retrieves, matches by rules, makes the one evidence call, and works out the experience relevance.
4. It returns the matching record (version 1):
   - skills, criteria (with retrieved passages and similarities), experience, the passages cited;
   - warnings, the prompt version, the models, and whether it was blind.

Nothing but the passages is stored. Screening keeps one AI call (v1) until C8-39 stores and scores this record and drops the v1 assessment.

## Consequences

- C8-39 has per-criterion evidence to credit: the deterministic levels and the checked verdicts. Scoring stays deterministic, and the AI never sets a score.
- Each new resume costs one embedding call more, a batch of a few passages, and each job version one more when first matched. The parse never depends on them.
- Retrieval quality depends on the embedding model. Retrieval only proposes; the LLM must quote, and the quote is checked. A poor proposal costs evidence, never invents it.
- The seniority keywords and year bands are starting points, to be calibrated in C8-41.
