# ADR-0125: One search over all candidates, in Postgres, that never puts a name in an address

- **Status:** Accepted (C9, audit item Q40)
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: "Does it cover everything a recruiter needs?" People could only be found inside one job's list, by name. A recruiter who remembered a person but not the job had no way to them.

## Context

- PRD §19 asks for finding candidates by who they are, what they can do and what their resume says.
- Row-level security keeps a full-text index from being used by the app's own database role: `@@` isn't leakproof, so Postgres checks the policy on every row first. That would read every resume of the organisation for each search.
- What people type is often a name, an email or a phone number. Addresses end up in logs, in history and in the `Referer` header.
- A colleague with a limited reach must not learn from a search that somebody applied elsewhere.

## Decision

1. **Postgres does it.** `candidate_search` holds one row for what is known about a person (name, email, phone, headline, skills) and one for each resume, as `tsvector`s with a GIN index. `refresh_candidate_search(id)` rebuilds a person's rows wherever their profile or resume changes. There is no second search system to run, secure and delete from.
2. **The index is read by a `SECURITY DEFINER` function** that compares the organisation itself (`app.org_id`, as every policy does) and gives back only ids. What those ids lead to is read as the app's role, under the policies.
3. **What is typed is taken apart as what is stored was** (`search_text`): "C++", "Node.js", "react/redux" and a phone number with or without its country code are found however they are written. Every word has to be there; from three letters on, the start of a word is enough.
4. **Someone found by who they are comes first,** then the others, newest first. For those found by a resume, the place in it is shown with the words marked. Matches are counted up to 1,000; beyond that the page says "more than 1,000".
5. **A resume counts only for a reader who reaches the job it was sent for,** and so do the filters (job, round, status) and the applications shown.
6. **The words travel in the body of a `POST`, and in the page's address only behind the `#`,** which a browser never sends. Reload and Back still work, and no log holds a name.
7. **On the web it is one box on every page** (Ctrl K, or ⌘ K), with the first six people and a way to all of them: the page "Candidates" with its filters.

## Consequences

- Measured on this PC with 50,000 made-up candidates, each with a 420-word resume, as the app's role (median of five; `backend/core/src/hirevion_core/candidates/search.py`): a name or an email 20–70 ms, a word one in four resumes has 180 ms, the same with a job and a status 370 ms, no words at all 20 ms. The first search after a start took up to 1 s. The slowest was the start of a word that every resume holds hundreds of times, which real text doesn't have: 2.1 s.
- The search rows took 95 MB of index for them. Building all 50,000 anew took a little over four minutes, once, in the migration.
- There is no spelling help: "Kafak" doesn't find "Kafka". It would need trigrams over names; to be added if people ask for it.
- Deleting a person deletes their search rows with them.
