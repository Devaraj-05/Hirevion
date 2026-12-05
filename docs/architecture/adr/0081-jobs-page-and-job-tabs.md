# ADR-0081: The Jobs page and a job's Description and Resumes tabs

- **Status:** Accepted (C8-24)
- **Date:** 2026-12-05
- **Sub-project:** C8-24, the third part of the web app redesign (C8-22 to C8-28; ADR-0079, ADR-0080)
- **Request:** the product owner, 2026-12-05: upload a job in any format; upload resumes "into that job only"; a professional, Apple-like app with the pages it doesn't need removed.
- **Plan:** `docs/superpowers/plans/2026-12-05-c8-24-jobs-page.md`.

## Context

- **Making a job:** the web app made a job from a form (`/jobs/new`), and the description was a second step on the job's page. C8-23 added `POST /api/v1/jobs/import`: one file becomes a draft job that fills itself in once it's read.
- **The job's page** had seven Radix tabs: Details (the whole form), Description, Resumes, Candidates, Ranking, Screening settings and History. The tab wasn't in the URL.
- **The jobs list** was the shared `DataTable`, with saved views and column choices, and said nothing about how far a job had got.
- **Missing figures:** the list knew resumes, ranked and interviews (C8-23), but not interviews held or people selected, nor whether the description was still being read. Nothing summed up a job's resumes.

## Decision

1. **Where a job stands, on the list and on the job.**
   - **`JobCounts`** gains `completed` (interviews completed, evaluating or evaluated) and `selected` (applications whose hiring status is selected). It also gains `description_status`, the latest description's status, read with one `DISTINCT ON` query per page.
   - **`JobSummary` and `JobResponse`** share these through `JobStanding`, so a job's page and its row agree.
2. **`GET /api/v1/jobs/{job_id}/resumes/summary`** (`candidates.view`, in scope, an EXPECTED matrix row).
   - **It returns `files` and `resumes`:**
     - `files` counts resumes and archives, which is what the list pages through;
     - `resumes` counts resumes only.
   - **It also returns:**
     - `ready`: parsed;
     - `failed`: failed or quarantined;
     - `reading`: the rest.
3. **Shared building blocks in `src/ui/`** (web only; `@hirevion/ui` is unchanged).
   - **`PipelineStrip`:** the surface's signature move. It shows five counts with words (Resumes, Ranked, Scheduled, Completed, Selected) on a hairline track, which fills with the accent up to the furthest stage reached. It is a group named "Where this job stands" (a fieldset with a hidden legend around a `dl`). `compact` is the version for table rows.
   - **`FileDrop`:** a drop zone whose real control is a labelled file input ("Choose files").
   - **`GroupedTable`:** one grouped-inset card with hairline rows, a caption, and loading and empty states.
   - **`PageControls`:** "26–50 of 312", rows per page (25, 50 or 100), previous and next. `useCursorPage` gains `pageIndex` and a `poll` callback; the page size is part of its key, so a change starts over.
4. **The Jobs page.**
   - **The header:** a large title with **Upload job**. `guardedPage` takes an `Actions` component for this.
   - **The upload sheet:** it opens from the right, and its open state is in the URL (`?upload=1`), so the header and the empty list open the same sheet.
     - Files are imported three at a time, one job per file, each with its own idempotency key.
     - Each row shows Sending, then Reading the description, then "Open {title}" as a link. A refused file shows the reason in words.
   - **The list:**
     - **Each row:** the job (title, and its reference), the status, a compact pipeline strip, and when it changed (from 1280 px wide).
     - **While a row's description is being read,** it says "Reading the description…", and the list reads itself again every 3 s.
     - **Filters:** the status filter stays in the section tabs, and the search stays.
   - **The admin** (`admin.users.manage`) gets a Recruiter filter (from `/jobs/choices`), and sees each job's recruiter after its reference.
5. **A job's page.**
   - **The top:** a back link, the title, the reference, the status and the recruiter. Then **Edit details** and the status moves; the archive confirmation stays.
   - **The pipeline strip** follows, from the job's own counts.
   - **The tabs** are the section's segmented control (links), kept in the URL: `?tab=description|resumes|ranking`. Job Description is the default.
     - Resumes and Ranking need `candidates.view`.
     - A tab is kept mounted once opened, so an upload running in one carries on while another is shown. The hidden tabs stop polling.
6. **Edit details:** a sheet with the title, location, work model, employment type, the experience range and the skills with their importance (`SkillPicker`).
   - Only the fields that changed are sent (`PATCH`).
   - The title is required, the experience must be 0 to 60, and the maximum can't be below the minimum.
7. **The Job Description tab.**
   - **While reading:** the status, in words. When reading fails, the reason with Retry; when the file is quarantined, it says so.
   - **A read description not yet in the job** offers the existing review form (kept, restyled).
   - **The job as described:**
     - a facts row (location, work model, experience, employment type);
     - skills grouped by importance;
     - the description, responsibilities and qualifications.
   - **The original file:** its name, type, size and date, with Download (`/api/v1/documents/{id}/download`) and Replace.
   - **No description yet:** a drop zone, or paste the text.
8. **The Resumes tab.**
   - **Figures:** Total, Ready, Reading, Failed and Ranked.
   - **Upload:** a drop zone for every format and ZIP, with the upload queue (three at a time, as before).
   - **The list:** the resumes a page at a time, with the total from the summary. A ZIP's resumes follow it, indented, when they're on the same page.
   - **The empty state** says "Resumes you upload here are used only for this job."
9. **Removed from the web app** (the server keeps every API):
   - the `/jobs/new` page and its manifest route;
   - the Details form (`job-form.tsx`);
   - the Candidates tab (`applications-panel.tsx`);
   - the History tab (`history-panel.tsx`, with `listJobVersions`);
   - the Screening settings tab and the defaults form (`screening/settings-form.tsx`, with its config calls), so the server's defaults apply;
   - their messages in both locales.

## Deviations from the plan

- **The admin's Recruiter column** is folded into the job cell's second line ("JOB-0042 · Asha Rao"), not a column of its own. At 1024 px, the job, status, the 18.5 rem pipeline strip and a recruiter column don't fit beside the sidebar without the table scrolling sideways. The filter is as planned.
- **The jobs list has no total** ("26–50", not "26–50 of N"). The list API pages by cursor and doesn't count, and a count per filter isn't worth a query yet. The Resumes tab has one, from its summary.

## Consequences

- **A job is made by uploading its description.** A job with no file has no web path any more (the API's `POST /jobs` stays). The end-to-end specs make such jobs through the API (`createJob` in `e2e/auth/support.ts`).
- **Without the Screening settings tab,** a job's weights, flags and blind mode are the organisation's defaults. Blind screening stays on by default. The API to change them stays for C8-25's schedule work or a later settings page.
- **The job's version history** has no web view. The versions are still recorded and audited.
- **The auth e2e suite:** `signedIn` now expects to land on Jobs (C8-22 changed `/`). The suite's other pages that C8-22 removed are still the end-of-build gate's to update.
