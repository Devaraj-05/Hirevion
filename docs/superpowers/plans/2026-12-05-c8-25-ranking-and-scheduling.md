# C8-25: the Ranking tab and the Schedule dialog

- **Design:** `docs/superpowers/specs/2026-12-05-c8-22-web-redesign-design.md`, § C8-25.
- **ADR:** ADR-0082.
- **Branch:** `feat/c8-25-ranking-schedule`, from `origin/main` (976405e).
- **Rules:** no code review (owner, 2026-12-02); only the changed files' tests plus lint; commit as Devaraj-05.

## Goal

A job's Ranking tab ranks a number of its read resumes, follows the run, and lists the ranked candidates a page at a time. The recruiter picks candidates and schedules their interviews in one dialog. The dialog sets the window, the length, the coding question and whether to send the invitations now. There are no interview templates in the web app any more.

## Server

1. **`AssignBody.duration_minutes`** (15–90, optional) and `Assignment.duration_minutes`.
   - The chosen length replaces the template's for the window check, the coding question's room (length − 10) and `Interview.duration_minutes`.
   - The core refuses a length outside 15–90 (`invalid-duration`).
2. **The organisation's standard template** (`templates.standard_template`).
   - It is used when no template is chosen and the job has none; this replaces the `no-template` skip.
   - It is made on first use from the interview defaults, with no skills of its own and `use_jd` on, so the job's required skills set the questions.
   - It is named "Standard interview", or "Standard interview N" when that name is taken, and audited as `template.created` with `standard: true`.
   - `organization_settings.standard_template_id` (migration 0034) points at it. It is made again if it was archived.
   - Two first uses at once take turns on the settings row.
3. **`ScreeningSummary.unranked`:** parsed applications with no screening result. It is what `count` takes from.
4. **`RankedApplication.interview_status`:** the application's latest interview, or null.
5. **Tests (written first; they fail before the change):**
   - In `test_assigned_interviews_api.py`:
     - the length is set with the standard template, which is shared;
     - 10 and 95 minutes are refused;
     - the chosen length bounds the window and the coding question.
   - In `test_interview_assignment.py`:
     - the job's template still wins;
     - the standard template is made once from the defaults, with no skills, stored and audited, and made again when archived;
     - two first uses at once make one.
   - In `test_screening_api.py`: `unranked` before and after a count, and each row's latest interview status.
6. Regenerate `packages/api-client`.

## Web

1. **`src/screening/ranking-tab.tsx`** (from `ranking-panel.tsx`):
   - **Figures:** Resumes, Ranked and Unranked (`aria-label` "Ranking at a glance").
   - **The rank control** (`candidates.manage`): "Rank [N] of {unranked} resumes". N is a whole number from 1 to the unranked count, and defaults to all of them; it sends `count`.
   - **While it runs:** "Ranking {done} of {queued}…" with a progress bar. `done` is the larger of the unranked count's fall and the ranked count's rise, capped at `queued`.
     - The run ends when `done` reaches `queued`, with a toast.
     - Results are read again on each poll, and a hidden tab doesn't poll.
   - **Other states:** with nothing to rank, "Every read resume is ranked", or, with none at all, a pointer to the Resumes tab. "{n} still being read" while resumes are read.
   - **The list:** a `GroupedTable` with select, rank, candidate (it opens the evidence sheet), match, required skills ("3 of 4", then the missing ones) and interview (the status in words, or "Not scheduled").
     - `PageControls` offers 25, 50 or 100 per page, with the total from `screened`.
     - Polling stops when the tab is hidden.
   - **Selection:** a checkbox per row and select-all on the page; it is kept across pages. A selection bar reads "{n} selected", with Clear and **Schedule interviews** (`interviews.manage`).
   - **The evidence sheet:** kept; its footer offers Schedule interview.
   - **Removed from the tab:** the stage actions, the recruiter and hiring-manager assignment, the reason dialog and the exports (the API keeps them).
2. **`src/interviews/schedule-dialog.tsx`** (from `assign-dialog.tsx`):
   - **Fields:**
     - the window: opens and closes;
     - the length: 15, 20, 30, 45, 60, 75 or 90 minutes, from the organisation's default when it is one of them, else 45;
     - "Include a coding question", with its languages, minutes and level;
     - "Send the invitations now" (on).
   - **Checked before sending:**
     - the window closes after it opens, and is at least the length;
     - the coding question takes 5 to (length − 10) minutes.
   - **The request:** it sends no template, `duration_minutes`, and the coding choice, always explicit.
   - **The result view:** "{n} interviews scheduled", "{n} invitations sent", the skipped people with their reasons in words, and Done.
3. **Deleted:**
   - the `/interviews/templates`, `/new` and `/[id]` pages, with their manifest routes and the section tab;
   - `template-form.tsx`, `template-page.tsx`, `templates-table.tsx`, `templates.test.tsx` and `settings-fields.tsx`;
   - the template API calls, keeping `getInterviewDefaults`;
   - their messages;
   - the interview page's link to its template, which becomes text;
   - `e2e/auth/interview-config.spec.ts`.
4. **Tests first:**
   - `ranking-tab.test.tsx`:
     - the figures;
     - rank N (default all, bounds, `count` sent);
     - progress to done;
     - a hidden tab doesn't poll;
     - selection across pages to the Schedule dialog;
     - the evidence sheet;
     - the interview status;
     - the empty states;
     - the blind badge.
   - `schedule-dialog.test.tsx`:
     - what's sent;
     - the default length from the defaults;
     - window checks;
     - coding bounds by length;
     - the result view with the invitations and the skipped.
   - Updates: `assigned.test.tsx` (the AssignDialog part moves), `job-page.test.tsx`, `permissions.test.ts` and `tabs.test.ts`.
5. **e2e:** `interviews.spec.ts` and `portal.spec.ts` schedule from the Ranking tab with the dialog; no template is made.

## Checks

- pytest on the three changed server test files, plus the models-match-migrations, golden path, interviews and authorization matrix tests.
- ruff and mypy on the changed packages.
- vitest on screening, interviews, jobs, page, auth and i18n; tsc; biome.
- The touched e2e specs where the local stack allows.
- Screenshots of the Ranking tab and the dialog at 1440 and 1024, light and dark.
