# ADR-0134: Every vector names its model, and a changed model rebuilds them

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 100
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".
- **Adds to:** [ADR-0034](0034-ai-routing-openrouter-nemotron.md) (one embedding provider), [ADR-0080](0080-own-jobs-job-upload-formats.md) (a resume's own vector), [ADR-0096](0096-hybrid-matching.md) (passages), [ADR-0097](0097-scoring-ranking-shortlist.md) (the order of people who tie).

## Context

- A vector turns a text into numbers. Two vectors say how close two texts are only when the same model made both. The cosine of two vectors from different models is an ordinary-looking number that means nothing.
- Passages named their model. The whole-document vectors of resumes, people and jobs didn't. After a change of model, a new resume was compared with an old job, and the wrong figure was shown and used to order people who tie.
- The runbook's advice was to upload everything again.

## Decision

- **A vector is kept with its model and its length.** In the code they travel as one value (`StoredVector`), and `compare` answers nothing for two models.
- **The database refuses the rest:**
  - a vector without a model, or with a length that isn't its own;
  - a similarity that doesn't name the one model it came from;
  - passages of one resume, or of one job version, from two models (checked at commit, so all of them can change together).
- **Vectors from before get their model from the record of the AI call** that made them, when only one model ever answered for that document. Otherwise they are marked `unknown` and compared with nothing.
- **A changed model starts a rebuild by itself.** The worker finds the vectors of another model and makes them again: jobs, then their passages, resumes, their passages, and people (a person's vector is copied from their latest resume, without an AI call).
  - Sixteen jobs or resumes go into one call. An organisation gets ten calls in a turn, then the next one has its turn.
  - An old vector stays until its new one is saved in the same transaction. What was edited meanwhile is left as it is.
  - One worker at a time has an organisation's rebuild. If it dies, another goes on after five minutes.
  - A text the AI refuses keeps its old vector, is counted, and doesn't stop the others.
- **It costs money, so it goes through the budget** like every other call. When the budget is spent or the AI is down it waits, says why, and tries again every ten minutes.
- **Settings > AI and usage shows it:** how many are made, what it has cost, and about what it will cost.
- **The similarity says "being rebuilt"** instead of showing a figure of the earlier model. When all vectors are ready, the figures are worked out again and people who tie are put in order.
- **While a job has similarities of two models, they don't order anybody.** People who tie then stand in the order they applied.

## Consequences

- Scores, categories and eligibility don't change: the similarity was never part of them. Only people with the same score, must-haves and relevant months can change places.
- A screening result was immutable. Its similarity is now the one figure that is worked out again.
- The candidate search isn't affected: it searches words, not vectors (ADR-0125).
- Vectors have 1,536 numbers. A model that can't give that length needs a migration first; the settings refuse nothing here, the database does.
- Passages of earlier versions of a job aren't made again: nothing reads them.
- During a release, an old worker that still runs can't save a vector, because it doesn't name the model. Its message is tried again and the new worker takes it.
- **Rejected:** a second set of columns to switch over at once (twice the storage, for a figure that only orders ties); a command to run by hand (it would be forgotten, as the runbook's advice was); guessing the model of earlier vectors from the settings of the day.
