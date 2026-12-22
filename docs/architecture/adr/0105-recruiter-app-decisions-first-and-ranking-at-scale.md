# ADR-0105: The recruiter app opens on the decisions that wait, and works for hundreds of resumes

- **Status:** Accepted (C8-44); amends ADR-0079 (type sizes), ADR-0081 (Close asks first), ADR-0083 and ADR-0084 (no "Choose a job" page; the Evaluation page lists every job) and the choosing of C8-33 (Rank can also take the next N)
- **Date:** 2026-12-22
- **Sub-project:** C8-44 (the UI/UX review of 2026-12-18, web app)

## Context

The review scored the recruiter app 21/40. What it found, worst first:

- A form had no `method`, so one sent before the page's scripts loaded was sent as a GET: the password went into the address, the browser's history and the server's logs.
- Interviews and Evaluation opened on "Choose a job". Nothing said which candidates were waiting for a decision, which is what a recruiter comes back for.
- "Close" closed a job at one click, and a closed job can't be reopened.
- The resume behind a ranking couldn't be opened anywhere.
- Ranking meant ticking each resume. With hundreds, the ranked list sat below a page of unranked ones, had no search, and its actions scrolled out of view. Scheduling didn't say whom it was for.
- The shared tokens' 14 px root drew every size an eighth smaller than DESIGN.md says: captions were 10.5 px.

## Decision

1. **Every form is `method="post"`,** in the app and in the shared UI package. A test reads the sources and fails on a form without it; a browser test signs in with JavaScript off.
2. **Interviews opens on "Awaiting decision":** interviews that ended and have no result yet, for every job the reader reaches, longest waiting first. The API's `status_group` gains `awaiting` (hiring status `interview_completed` or `additional_review`, the same rule as the dashboard's `pending_reviews`). "All interviews" is beside it, kept in the address. An evaluation shows its place in the queue with Previous and Next (the first 100 are read).
3. **Results stay in the tables** (the owner's choice, C8-26), but as a deliberate act: the question names the person and the job, says they aren't told automatically and that it can be changed, and the button says what it does.
4. **Closing a job asks first,** as archiving does, and suggests pausing.
5. **A resume opens in a new tab** from the Resumes tab and from the ranking's explanation. `GET /documents/{id}/download?view=true` serves it inline only for PDF, JPEG, PNG and plain text; anything else (HTML above all, which could run scripts) is still a download. `can_open` says whether the virus scan has passed it. Every opening is audited, with `view`.
6. **Ranking for hundreds:** Rank also takes the next 25, 50, 100, 250 or 500, or all of them, oldest first (the API's `count`). Nothing is ranked without a click (C8-33 stands). The unranked list folds away once some are ranked. `GET /jobs/{id}/screening-results` gains `q` (name or email). A bar that stays at the bottom of the window schedules, shortlists or rejects those ticked; rejecting names them and asks why. Scheduling names everyone, lets one be left out and states the time zone.
7. **The app's root is the reader's own text size** (100%), so sizes are what DESIGN.md says. Nothing is under 12 px. The candidate portal is served by the same app and changes with it; the desktop app keeps its own root.

## Consequences

- At 1024 px fewer columns fit: the ranking hides experience and skills, the queue the date. They are in the row's evaluation.
- A search on the ranked list has no total, since nothing counts what it finds.
- At most 200 interviews are scheduled and 500 decisions made at once, the API's limits; the bar says so.
- Still open from the review: the Proctoring tab puts what needs review last (W7), keyboard shortcuts and kept list positions (W8), the pipeline strip's meaning (W9), and an admin view of who needs attention (W10).
