# ADR-0083: The job's Interviews tab, the Interviews page and the Result

- **Status:** Accepted (C8-26)
- **Date:** 2026-12-06
- **Sub-project:** C8-26, the fifth part of the web app redesign (C8-22 to C8-28; ADR-0079 to ADR-0082)
- **Request:** from the product owner on 2026-12-05:
  - follow and decide a job's interviews;
  - an Interviews page with the figures and a job filter.
- **Plan:** `docs/superpowers/plans/2026-12-06-c8-26-interviews.md`.

## Context

- **The old Interviews page** listed every interview the reader could reach, with status-group tabs and a search. Each row opened `/interviews/[id]`, a page of its own with the session, the monitoring panel, the prepared questions, accommodations, the transcript and the scorecard.
- **The review workspace** (`/interviews/[id]/review`, ADR-0078) already carried the evaluation, the integrity events, the code and the hiring decision. C8-27 replaces it with the Evaluation page.
- **The interview list** (`GET /api/v1/interviews`) said nothing about where the candidate stood or how the AI scored them. So a recruiter couldn't decide from the list.
- **The hiring workflow** (`hiring/workflow.py`) already has the rules for a result:
  - Selected only after the interview;
  - a reason for Selected, Rejected, On hold and Additional review;
  - a decision after the interview needs `hiring.decide`.

  The screening workflow also refuses a rejection or a hold while the candidate has an interview scheduled or under way ("cancel it first").

## Decision

1. **`InterviewSummary` says where the candidate stands.**
   - **The new fields:**
     - `candidate_email`, moved up from `InterviewResponse`;
     - `hiring_status`, the application's status;
     - `result_choices`, the results this reader may give now;
     - `overall_score`, from the latest ready evaluation.
   - **Who sees what:**
     - `hiring_status` needs `candidates.view`, and is null without it;
     - `result_choices` also needs `candidates.manage`, and is empty without it;
     - `overall_score` needs `reports.interview.view`.

     So an interviewer reads the interview, not the hiring decision.
   - **The choices** are `workflow.allowed_targets` narrowed to Selected, Rejected, On hold and Additional review. They are empty while the candidate has an interview scheduled, invited, in progress or interrupted, because the API refuses a result then. The recruiter cancels the interview first, as the API's message says.
   - **Cost:** two queries for the whole page. One reads the applications with "has a finished interview" and "has one to come" as `EXISTS`. The other reads the latest ready evaluation per interview (`DISTINCT ON`, newest sequence first).
2. **The dashboard counts the results.**
   - `DashboardSummary` gains `selected` and `rejected`. Each counts the distinct applications among the counted interviews (the same job, recruiter and own-scope filters) by hiring status.
   - Both are null without `candidates.view`.
3. **One table, `InterviewsTable`,** serves the job's tab and the Interviews page.
   - **The columns:**
     - the candidate, with their email (or the reference);
     - the job, only when the table isn't for one job;
     - the window;
     - the interview's status;
     - the AI score, with one decimal and its band in words (Strong, Good, Mixed or Weak, from `scoreBand`);
     - the Result;
     - a row menu.
   - **Pages** of 25, 50 or 100, with previous and next.
   - **Polling:** every 10 seconds while a row is in progress, interrupted or being evaluated, and only while the tab is the one shown.
   - **The row menu** holds what the status allows: send or resend the invitation, reschedule, cancel, and Open evaluation once the interview has ended (for `reports.interview.view`).
4. **The Result.**
   - **What it shows:** the candidate's result, or Pending for anything not yet decided. Pending is a display state, not a hiring status.
   - **No choices:** the result is a plain badge.
   - **With choices:** it's a button that opens the choices. Each choice asks "Why …?" in one line, kept with the decision in the audit log. Save calls `POST /applications/{id}/hiring-status`. The list and the figures then refresh, and a toast says "{name}: rejected".
5. **The job's page** gains an Interviews tab (for `interviews.view`), kept in the URL like the others.
6. **The Interviews page** (`/interviews?job=`).
   - **The figures:** five tiles (Scheduled, In progress, Completed, Selected, Rejected) from `/api/v1/dashboard`, for all the reader's jobs or the chosen one (`dashboard.view`).
   - **The job picker:** a searchable menu of the reader's jobs (twenty at a time, by title or reference) and All jobs. The choice is kept in `?job=`.
   - **With no job chosen,** the page says "Choose a job to see its candidates".
   - **A reader who can't list jobs** (an interviewer) gets every interview they review, with the job column and no picker.
7. **Removed from the web app** (the server keeps every API):
   - the old list's status-group tabs and search;
   - the `/interviews/[id]` page, with its manifest route and messages;
   - its modules: the monitoring panel, the proctoring state, the session, accommodations, prepared questions, transcript and scorecard cards, and their tests.

   The reschedule and cancel dialogs moved to `interview-dialogs.tsx`. `analytics-panel.tsx` stays for C8-27's Proctoring tab.
8. **The review workspace's back link** goes to the job's Interviews tab.

## Deviations from the plan

- **No `recommendation` field.** The evaluation has no recommendation of its own (PRD §6 scores competencies and an overall score), so the table shows the score's band in words instead.
- **No result before the interview ends or is cancelled.** The plan offered Rejected and On hold on any row. The live run showed that the API refuses both while an interview is still to come (409, `interview-active`). So the list offers no result then, rather than a choice that fails.
- **A rejection before any interview** doesn't count in the dashboard's Rejected. The figure counts only applications among the counted interviews.

## Consequences

- **A recruiter decides from the list.** The reason rule and `hiring.decide` stay on the server, which checks every change again.
- **Rejecting someone whose interview is still to come takes two steps:** cancel the interview with its reason (the candidate is told), then give the result.
- **The auth e2e spec** `e2e/auth/interviews.spec.ts` follows the job's Interviews tab and the picker. Like the rest of the auth suite, it runs in the end-of-build gate. The golden-path and interview-session specs already depend on pages removed in C8-22, and are left for that gate too. (2026-12-31: `hv whole-path` replaced the golden-path spec, [ADR-0165](0165-the-whole-path-in-one-run.md).)
