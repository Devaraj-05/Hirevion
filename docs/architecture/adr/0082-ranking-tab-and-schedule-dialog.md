# ADR-0082: The Ranking tab, the Schedule dialog and the organisation's standard template

- **Status:** Accepted (C8-25)
- **Date:** 2026-12-05
- **Sub-project:** C8-25, the fourth part of the web app redesign (C8-22 to C8-28; ADR-0079, ADR-0080, ADR-0081)
- **Request:** from the product owner on 2026-12-05:
  - rank N of a job's resumes;
  - select ranked candidates and schedule their interviews, with links and sign-in details emailed;
  - set the interview's settings when scheduling, with no Templates page.
- **Plan:** `docs/superpowers/plans/2026-12-05-c8-25-ranking-and-scheduling.md`.

## Context

- **The Ranking panel** screened a whole job or chosen applications, listed results with stage actions (shortlist, hold, reject with a reason), assigned recruiters and hiring managers, exported CSV, and opened the old assign dialog.
- **The assign dialog** made the recruiter pick an interview template. A job with no template and no template chosen was skipped as `no-template`. Templates had three pages of their own (list, new, edit) with the defaults form.
- **C8-23** added `ScreenRequest.count` (rank the oldest N unranked). But the summary had no unranked count to cap it with, and a ranked row didn't say whether its interview was scheduled.
- **The owner's decision (2026-12-05):** the interview's settings are chosen in the Schedule dialog (the window, the length, coding and send now), and there is no Templates page.

## Decision

1. **The length is chosen when scheduling.**
   - **`AssignBody.duration_minutes`** (15–90, optional) becomes `Assignment.duration_minutes`. The core refuses a length outside 15 to 90 (`invalid-duration`, on the `duration_minutes` field).
   - **The chosen length overrides the template's.** It governs the window check, the coding question's room (the length less 10 minutes) and `Interview.duration_minutes`.
2. **The organisation's standard template** (`interviews/templates.standard_template`).
   - **When it's used:** when no template is chosen and the job has none. It replaces the `no-template` skip.
   - **The first time it's needed,** it is made from the organisation's interview defaults. It has no skills of its own and `use_jd` on, so the job's required skills drive the questions.
   - **Its name** is "Standard interview", or "Standard interview N" when that name is taken. It is audited as `template.created`, with `standard: true` in the details.
   - **`organization_settings.standard_template_id`** (migration 0034; on delete, set null) points to it.
     - It is made again if it was archived.
     - Two first schedulings at once take turns on the settings row (`FOR UPDATE`), so only one template is made.
   - **A job's own template** still wins, and the API still takes `template_id`.
3. **What the Ranking tab needs to know.**
   - **`ScreeningSummary.unranked`:** parsed applications with no screening result, counted in the same query as `screened`. This is the number that `count` draws from.
   - **`RankedApplication.interview_status`:** the status of the application's latest interview, or null. One `DISTINCT ON` query per page.
4. **The Ranking tab** (`src/screening/ranking-tab.tsx`, which replaces `ranking-panel.tsx`).
   - **Figures:** Resumes, Ranked and Unranked, using the new `Figures` building block (`src/ui/figures.tsx`), which the Resumes tab now shares.
   - **The rank control** (`candidates.manage`) reads "Rank [N] of {unranked} resumes".
     - N defaults to all the unranked resumes, and must be a whole number from 1 to that count. It sends `count`.
     - "The oldest first. Each resume is read against this job only."
   - **While a run goes:** "Ranking {done} of {queued}…" with a progress bar. `done` is the larger of the unranked count's fall and the ranked count's rise, capped at `queued`.
     - A resume that is given up on moves to review, and so leaves the unranked count; the run still ends.
     - The results are read again on each poll. A hidden tab doesn't poll.
   - **Other states:**
     - "Every read resume is ranked";
     - no resumes yet;
     - "{n} still being read";
     - a reader without `candidates.manage` is told how many are waiting.
   - **The list:** a `GroupedTable` with PageControls at 25, 50 or 100 per page, totalled from `screened`. Each row has:
     - select;
     - rank;
     - candidate (a button that opens the evidence sheet, with the flag and blind badges);
     - match;
     - required skills ("3 of 4", then "Missing …");
     - interview (its status, or "Not scheduled").
   - **Selection:** a checkbox per row and select-all on the page, kept across pages. A selection bar, a section named "{n} selected", has Clear and **Schedule interviews** (`interviews.manage`).
   - **The evidence sheet** is kept; its footer offers Schedule interview for that candidate.
5. **The Schedule dialog** (`src/interviews/schedule-dialog.tsx`, which replaces `assign-dialog.tsx`).
   - **Fields:**
     - the window: opens and closes;
     - the length: 15, 20, 30, 45, 60, 75 or 90 minutes. It starts from the organisation's default when that is one of these, and from 45 otherwise;
     - "Include a coding question", with its languages, minutes and level (C8-11);
     - "Send the invitations now", on by default.
   - **Checked before sending:**
     - the window closes after it opens, and is at least the length;
     - the coding question takes 5 to (length − 10) minutes, at most 45.
   - **The request:** `POST /interviews/bulk` with `duration_minutes`, the coding choice made explicit, and no template, so the standard template applies.
   - **The result** is a status: "{n} interviews scheduled", "{n} invitations sent", and anyone skipped, with the reason in words. Done closes it.
6. **Removed from the web app** (the server keeps every API):
   - **The template pages:** `/interviews/templates`, `/new` and `/[id]`, with their manifest routes and the section tab.
   - **Their modules:** the form, page, table and settings fields; the template API calls, keeping `getInterviewDefaults`.
   - **On the interview page,** the template link is now plain text.
   - **From the Ranking tab:**
     - the stage actions and the reason dialog;
     - the recruiter and hiring-manager assignment;
     - the CSV export.
   - **Their messages** in both locales, and `e2e/auth/interview-config.spec.ts`.

## Deviations from the plan

- **The end of a run** is said in the rank control ("4 resumes ranked.", in a polite live region), not in a toast. A toast would vanish, but the tab is where the recruiter is looking, and the line stays until the next run.

## Consequences

- **Scheduling works for any open job.** The interviews of jobs with no template share the standard one. Changing it now needs the API, as the owner chose.
- **No web view for shortlisting, holding or rejecting a ranked resume.** C8-26's Result dropdown covers the decision after the interview. The stage and export APIs stay for a later page or an ATS.
- **The organisation's interview defaults** set the standard template once, when it is made; editing the defaults later doesn't change it. The length, window and coding question are chosen per scheduling anyway.
- **The auth e2e specs** (interviews, portal, screening) schedule from the Ranking tab. Like the rest of the auth suite, they run in the end-of-build gate.
