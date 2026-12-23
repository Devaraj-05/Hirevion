# ADR-0133: Resume scores beside what happened later, and too many must-haves

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 32
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".
- **Adds to:** [ADR-0097](0097-scoring-ranking-shortlist.md) (the score and its categories), [ADR-0055](0055-analytics-and-kpis.md) (the figures page), [ADR-0095](0095-eligibility-engine.md) (gates).
- **The definitions:** [docs/analytics/metrics.md](../../analytics/metrics.md).

## Context

- The score had been checked against scenarios we wrote. Nothing compared it with what became of real people.
- A job description often lists ten things as required. Each becomes a gate, and nearly nobody is left. The recruiter saw an empty list and no reason.

## Decision

- **Four later results** stand beside the resume score: the interview's score, what the people who met them recommended, the decision after the interview, and how the job went.
- **How the job went is one choice** a recruiter makes on the Evaluation page of somebody who was selected: never started, left in the first months, below, as or above expectations. It can be changed and taken back, is in the audit log, and is deleted with the candidate. There is no free text.
- **One figure with its range.** Spearman's rank correlation, compared inside each job. Without that, a job with high scores and good people would look like proof.
- **It refuses to conclude** from fewer than 30 people, or from fewer than 10 with a good and 10 with a poor result. The counts are still shown, without a percentage.
- **"No link found" isn't "no link",** and the page says so by its range.
- **What bends the figures is named beside them:** only people with high scores get far enough to have a result; those who decided saw the score; both scores come from an AI; the scores were made with different settings.
- **Somebody turned away without an interview isn't counted** in the decisions. That decision follows the score, so it would confirm any score.
- **Nothing changes by itself.** No weight, threshold or gate moves because of these figures.
- **A warning about gates** appears on the criteria, while they are edited, and before the job is opened. It comes with more than five gates, or when the gates turn away eight in ten of at least ten ranked people. It gives the reason, and names the gates that turn people away alone.
- **It is a warning, not a rule.** The job can be opened anyway.
- **The same figures in a terminal:** `uv run hv score-results`.

## Consequences

- There is no figure yet: it needs real hires. A small company may take a year to reach 30 people with a job outcome. The interview's score gets there first.
- The limit of five is a judgement, not a finding. Its reason is arithmetic: when each gate is met by 85 of 100 suitable people, five leave 44 and ten leave 20.
- People ranked before a gate was added aren't counted for the gates until they are ranked again.
- **Rejected:** adjusting the weights from the results (with so few people it would learn chance, and it would repeat past decisions, fair or not); counting every rejection; a rating with stars and a comment about the person (it would become a record of performance, which this product isn't for); refusing to open a job with many gates.
