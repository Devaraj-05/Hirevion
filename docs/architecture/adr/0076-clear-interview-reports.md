# ADR-0076: Clear interview reports: a summary, five tabs and the AI's scores at once

- **Status:** Accepted (C8-19). Supersedes ADR-0031's hide-until-scored rule; amends ADR-0047 and ADR-0048's placement.
- **Date:** 2026-12-04
- **Sub-project:** C8-19 (the owner's request of 2026-12-04, part 2 of 2)
- **Request:** the product owner, 2026-12-04: "Improve the analytics and evaluation metrics of the interview in the admin and recruiter pages; maintain clear and user-friendly reports."
- **Design:** `docs/superpowers/specs/2026-12-04-c8-18-evidence-and-reports-design.md`.
- **Plan:** `docs/superpowers/plans/2026-12-04-c8-19-clear-interview-reports.md`.

## Context

- **The interview page** (interview `01a23f5a-…`) was one scroll of about 12,600 px: overview cards, analytics, the integrity part with its pictures, monitoring, the transcript, the evaluation, the prepared questions and the history.
- **The AI's scores showed as "—"** until a reviewer had scored every question (ADR-0031).
- **The report page** was about 11,500 px of tables.

## Decision

1. **A summary header above everything** (`InterviewSummary`):
   - **The AI's overall score** with a plain-language band: strong ≥ 8, good ≥ 6, mixed ≥ 4, weak below. It is labelled "The AI's assessment, not a hiring decision". Hiring recommendations stay the Hiring Manager's (PRD §6).
   - **The integrity level:** serious with any critical event, some concerns with warnings only, clean otherwise. Events a reviewer dismissed are not counted. It is shown with a dot **and** words.
   - **The length** against the plan, and the questions answered.
   - **"Report and PDF".**
2. **Five tabs** (`Tabs` from `@hirevion/ui`):
   - **Overview:**
     - the headline figures and the score per skill;
     - the score per criterion: each rubric criterion's average over the answered questions;
     - the evaluation's strengths and concerns;
     - integrity at a glance: the counts by severity, the kinds of event that matter most (each once, with how many times and when it first happened), and "See the pictures".
   - **Questions & answers:** the scores per question, the time per answer, speech, the numbers table, and the evaluation card with each question and the reviewer's scoring.
   - **Integrity:**
     - the timeline and events, with the pictures loaded at once. Opening the tab is the audited look of ADR-0048; its five-minute links and "Load the pictures again" stay.
     - The pictures can be filtered by event and severity. A click enlarges one in a dialog with Previous / Next and "Open in a new tab".
     - The live monitoring panel.
   - **Transcript.**
   - **Details:** the overview, policy, reviewers, emails, accommodations, prepared questions and history.

   The page opens on Overview for an evaluated interview, on Integrity while one runs, on Transcript otherwise, and on Details before an interview starts.
3. **The AI's scores show at once** everywhere: the analytics, the evaluation card and the review workspace. `useEvaluationGate().revealed` is true once the evaluation has loaded. The "scored X of Y" banner and "Show the scores without scoring" go. A reviewer's own scores still override the AI's.
4. **The report page** (`/reports/interview/[id]`) opens with the same summary and scorecard above its sections. The PDF is unchanged: its first section is already the executive summary.
5. **No new endpoint or dependency.** Everything comes from the existing interview, analytics, evaluation and evidence answers. The logic sits in `interviews/report-model.ts` (`scoreBand`, `integrityLevel`, `criteriaAverages`, `topEvents`, `pictureMatches`).

## Consequences

- An admin or recruiter sees the result, its integrity and its length in one screen, and goes deeper by tab.
- Reviewers see the AI's numbers before forming their own (the anchoring ADR-0031 avoided). The owner chose this; the AI's scores are labelled as such.
- The pictures load as soon as the Integrity tab is opened, and each such opening is an audited look.
- Tests that reached the policy, history or pictures from the page's first view now open the tab first.
