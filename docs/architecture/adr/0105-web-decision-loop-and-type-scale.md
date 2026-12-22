# ADR-0105: The web app's decision loop, its confirmations and its type scale

- **Status:** Accepted
- **Date:** 2026-12-22
- **Sub-project:** the UI review of 2026-12-18, findings W1, W2, W3 and W6 (approved by the owner).
- **Builds on:** ADR-0023 (the hiring workflow), ADR-0079 (the web redesign), and C8-26 and C8-27 (Interviews and Evaluation).

## Context

- **W1:** the shared `Form` had no `method`. A submit before React hydrates is the browser's own, by default a GET, so it put the email and the password in the address: into history, proxy logs and the `Referer` header.
- **W2:** reading an evaluation and deciding is what a recruiter repeats every day, but Interviews and Evaluation both opened on "Choose a job". The result could be given from a list, without opening the evidence.
- **W3:** "Close" on a job acted on one click, can't be undone, and reads like closing a window.
- **W6:** DESIGN.md's sizes are rems of 16 px, but the shared stylesheet sets the root to 14 px, so all text rendered 12.5 % smaller.

## Decision

### Forms before hydration (W1)

- `Form` (`@hirevion/ui`) renders `method="post"`. A submit React doesn't handle carries its fields in the body. Next answers such a POST with the page itself.
- A new `SubmitButton` stays disabled until hydration. That also stops Enter, which needs an enabled default button. The forms that are in a page's first markup use it: sign-in, forgotten and new password, the Account email and password cards, and the portal's three.
- Hand-written `<form>`s are unchanged: none that takes typed text gives its fields a `name`, so the browser has nothing to send.
- `e2e/no-javascript.spec.ts` submits both sign-in pages with JavaScript off.

### The decision queue (W2)

- **`GET /interviews?status_group=awaiting`:** the held interviews (completed, evaluating, evaluated) whose application is still `interview_completed` or `additional_review`, the longest waiting first (by `updated_at`, as cursor paging needs a column that is never null).
  - It is one more value of an existing parameter: same route, resource scope, reviewer rule and paging. There is no migration.
  - It also needs `reports.interview.view` and answers 403 without it, because it tells what `/reviews/pending` tells.
  - `/reviews/pending` itself wasn't enough: it stops at 100 and has no job filter, job id or email.
  - `AWAITING` moved to `hiring/workflow.py`, so the queue, `/reviews/pending` and the dashboard's count share one definition.
- **Interviews** opens on **Awaiting decision**, with its count, for all jobs or the chosen one. **All interviews** (`?view=all`) is the list that was there. Readers who can't list jobs or open evaluations keep that list alone.
- **Evaluation** lists every finished interview until a job is chosen.
- **Previous and Next** step through the list the evaluation was opened from: the queue (`&queue=all` or `&queue=job`), else the job's finished interviews.
  - The list is read once, when the page opens, so a decision doesn't move the reader's place.
  - It holds 100. An interview beyond them has no Previous and Next.
  - ↑ and ↓ work only while one of the two buttons has the focus. Anywhere else they scroll the page, which a keyboard user needs on a long evaluation.
- **The result** is given on the evaluation only; lists show it as a badge. The exception is an interview that was never held (cancelled, expired, abandoned): it has no evidence and no evaluation page, so the Interviews list keeps the control for it.
- **Giving a result** opens a dialog: for whom, for which job, what follows and why. It says Hirevion doesn't tell the candidate, because a status change sends nothing; they only ever see a report someone releases (ADR-0023).

### Closing a job (W3)

- The button reads "Close job…". Its dialog names the job and what follows: it can't be reopened, no more interviews can be scheduled, and candidates already invited can no longer start theirs. The last is what the API does (`candidate_access`: an interview starts only while its job is open), and the review hadn't noted it.
- **Reopening a closed job** (the review's "better still") is not built. It changes the job's state machine and what happens to invited candidates, which is the owner's decision.

### The type scale (W6)

- The web app sets `html { font-size: 100% }`. The desktop app keeps the shared 14 px. The candidate portal is part of the web app, so it grows too.
- Nothing is set below 12 px. The compact pipeline's stage names appear once, in the Jobs column header; each strip still names its counts for screen readers.
- Everything is wider by a seventh, so at 1024 px:
  - the sidebar is 208 px (it had become 240) and the page's side padding 32 px;
  - columns that matter less drop out below 1280 px: Selected · rejected on Recruiters, Experience on Ranking, the job (moved under the name) on the interview lists, and the AI score among all interviews;
  - `GroupedTable`'s scroll area is positioned, so its visually hidden header text no longer widens the page.

## Consequences

- Deciding from a list takes one more click, on purpose.
- Links to `/interviews` now open the queue; the full list is `/interviews?view=all`.
- A page someone opened with a larger browser font grows with it, which 14 px prevented.
