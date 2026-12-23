# ADR-0124: Each job has its own rounds, beside the hiring status and not instead of it

- **Status:** Accepted (C9, audit item Q36); adds to ADR-0023 (the hiring workflow)
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: "Is Round 1 shortlisting covered?" There was one shortlist and one AI interview; a second round, or a talk with HR, had no place in the product.

## Context

- The hiring status has nine fixed values (PRD §72). Three of them follow the AI interview by themselves, and the final decision needs a permission, a finished interview and a reason. Reports, analytics and the audit log are built on them.
- Teams name and count their rounds differently, and differently for each job. Adding "round 2" to the nine would either be too few or make a second set of rules for the same decision.

## Decision

1. **A round says where a candidate stands. The status says what was decided.** `applications.round_id` points at one of the job's `job_rounds`; nothing about rounds changes a status, and no status change moves anybody, with one exception: shortlisting someone who is in no round starts them in the first, because it is the same person's decision.
2. **A job's rounds are a list,** each with a name, a kind (AI interview, live interview, assessment, HR, other), who runs it, and what to find out in it. They are saved all at once, so an order can't be half changed. A round left out is archived, not deleted, and only once no undecided candidate is in it (`409 round-in-use`).
3. **Only a person moves candidates,** one or up to 500 at once, with a reason. A preview answers who would move and who would stay, and why: already there, already selected or rejected, or an interview for their round isn't finished. `round_moves` keeps who, when and why, and is only ever added to.
4. **An AI interview round can have its own interview template.** An interview is set up from the template chosen for it, else the round's, else the job's, else the organisation's. It keeps the round it was held for.
5. **In a round held by a person,** whoever runs it, whoever manages candidates and hiring managers write a note: a recommendation, optional scores and the reasons. It is a `hiring_inputs` row with a round, so it shows wherever people's recommendations do. It informs the decision and moves nobody.
6. **The organisation can say which rounds a new job starts with.** Jobs that exist keep what they have, and a job without rounds works as before.

## Consequences

- The ranking can be read by round, and its export has a column for it. Reports and analytics, which count statuses, needed no change.
- Moves are ordered by the moment they were written, not by the start of their transaction: of two people moving someone at once, the one who waited comes second.
- There is no automatic move, for example "over 70 goes to round 2". The PRD keeps such decisions with people.
- A live interview by a person isn't held inside Hirevion: the round says that it takes place and keeps its outcome.
