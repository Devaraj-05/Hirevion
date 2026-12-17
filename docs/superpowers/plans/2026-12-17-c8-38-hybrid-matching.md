# C8-38: the hybrid matching engine

The fourth of seven parts of the screening redesign. The master plan is `C:\Users\devar\.claude\plans\review-the-complete-prd-async-pnueli.md`, and the ADR is ADR-0096.

**Goal:** match a job's criteria against a resume the way a careful recruiter would:

- **Skills:** deterministic first. A direct match or an alternative the job accepts is final; a skill counts once however often it's written; a taxonomy relation is recorded apart, as a weaker match.
- **Semantic retrieval:** the resume's jobs, projects and summary are embedded once, in the resume's own words; the job's title, responsibilities, skills and domain are embedded per job version. pgvector proposes the closest passages for each criterion. It proposes evidence and never proves it.
- **One constrained LLM call** judges what rules can't: responsibilities, projects, domain, seniority and the skills not settled deterministically. It cites passages; every quote is checked against the passage it cites, and a match without checked evidence is unknown and marked for review.
- **Experience relevance in months:** the merged months of the jobs that show a must-have skill at work or a matched responsibility, with recency, title similarity and seniority alignment.

Scoring, storing the matches in results, and replacing the v1 assessment call are C8-39's. This part builds the engine and embeds resume passages in the pipeline; screening keeps one AI call until then.

## Steps (TDD: each test written failing first)

1. **Passages** (`screening/passages.py`, migration 0040 `document_passages`):
   - **Building them** (pure):
     - a resume gives its summary, one passage per job (its line, duties, achievements, technologies) and one per project, each from the resume's verified quotes;
     - a job gives its title (with its other titles), each responsibility, each skill (with the description's words) and its domain and industry.
   - **The table:** the owner (a document, or a job and its version), kind, ordinal, text, page, section, `vector(1536)`, model. RLS; select, insert and delete for the app.
   - **When they're embedded:**
     - a resume's, after it's parsed, as passages (`resume.passages`); a failure leaves the parse as it is;
     - a reused copy takes its original's;
     - a job version's, when it's first matched, as queries (`job.passages`);
     - a resume's passages from another embedding model are embedded again.
   - **Retrieval:** one pgvector query gives the top-k resume passages for each of the job version's passages, using the same model only.
2. **Deterministic skill matching** (`screening/matching.py`, pure):
   - direct (the same skill: name, alias or id), alternative (one the job accepts), related (implies, related or broader, from `skill_relations`), or none;
   - the evidence level, months and last use, against the skill's minimum evidence and years;
   - the skills not settled this way (related, none, soft) go to the LLM.
3. **The evidence evaluation** (`screening/evidence.py`, `screening-evidence-v1`, purpose `screening.evidence`):
   - **The call:** one call per application. It sends the criteria and the retrieved passages, blinded when the job is, each passage fenced as data.
   - **The reply per criterion:** status (`match`, `partial`, `no_match`, `unknown`), evidence (passage and quote), reasoning of at most 200 characters, and confidence.
   - **Checks:**
     - an unknown passage or a quote not inside its passage is dropped;
     - a match or partial with no checked evidence becomes unknown and is marked for review;
     - quotes given with no_match or unknown are a contradiction, which is flagged;
     - a skill matched without naming it is partial (inferred);
     - reasoning about who someone is (the protected words) is dropped.
   - **The evidence level** comes from the cited passages, never from the model.
4. **Experience relevance** (pure):
   - relevant months: the merged months of professional jobs that show a must-have skill at work or are cited by a matched responsibility;
   - months since the last relevant work;
   - each job's similarity to the job's title (embeddings);
   - seniority alignment, from titles and professional years.
5. **`match_application`:**
   - reads the application's resume (its own, or the record's original);
   - embeds what's missing, retrieves, matches deterministically, evaluates once, and works out the experience relevance;
   - returns the matching record without storing it; C8-39 stores and scores it.
6. **Docs:** ADR-0096, the runbook, STATUS and PENDING.

## Tests

- `core/tests/test_matching.py`:
  - passages from a profile and a job;
  - the deterministic matrix: direct, alias, REST synonyms, alternative, related kept apart; Java/JavaScript, React/Angular, PostgreSQL/MongoDB, AWS/Azure never match; once however often written; evidence and years;
  - which skills go to the LLM;
  - experience relevance.
- `core/tests/test_evidence.py` (mock LLM): every check above, no call without criteria or passages, the prompt fences its data.
- `core/tests/db/test_passages.py`:
  - the pipeline stores passages, keeps the parse on an embedding failure, and copies them for a reused copy;
  - job passages are embedded once per version;
  - retrieval with bag-of-words embeddings, same model only, and re-embedding;
  - `match_application` end to end with one LLM call and blinded passages.
- The schema tests (`test_models_match_migrations`, the isolation harness), and migration 0040 down and up.
