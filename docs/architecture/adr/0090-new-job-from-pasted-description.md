# ADR-0090: A new job can be made from a pasted description as well as from a file

- **Status:** Accepted (C8-31)
- **Date:** 2026-12-08
- **Amends:**
  - ADR-0080: `POST /api/v1/jobs/import` takes `text` as well as `file`.
  - ADR-0081: the Jobs page gains Paste description, and the sheet is New jobs.
  - ADR-0089: Upload job still opens the file manager at once.
- **Request (owner, 2026-12-08):** "im [un]able to paste of the Job Description from the UI. we should have to options like either we can upload or we can paste it."

## Context

- **A job's Description tab** already takes pasted text (Replace → Paste text; `POST /jobs/{id}/jd` with `text`).
- **Making a job** from the Jobs page took only files (`/jobs/import`, C8-23). A description copied from a careers page or an email had to be saved as a file first.

## Decision

### Server

`POST /api/v1/jobs/import` takes either `file` or `text` (multipart form).

- **Text:** `jobs.import_job_text` makes the draft and stores the text with its description document (`submit_jd_text`).
  - The job is titled from the text's first line with words, at most 80 characters, cut at a word.
  - The job is filled in once the text is read, exactly as an imported file is (`fill_imported_job`), and recorded as `job.imported`.
- **Neither, or blank text:** 422 `description-required`.
- **Over 100,000 characters:** 422 `too-long`. A refused description makes no job.
- **Unchanged:** the permission (`jobs.create`) and the Idempotency-Key.

### Web

- **The Jobs page header and the empty list** show Paste description (secondary) beside Upload job (primary).
  - Upload job still opens the file manager directly.
  - Paste description opens the sheet ready for text.
- **The sheet,** now "New jobs", has two choices, Upload files and Paste text, kept in the URL (`?upload=1` or `?upload=paste`).
  - **Paste text:** a 12-row box with a hint (the job is named from its first line until it's read) and Create job.
  - **After Create job:** the box empties for the next description, and the job joins the same list as uploaded files: sending, reading, then "Open {title}".
  - Empty text is refused in place; refused text says why.

## Consequences

- Jobs can be made from wherever their description lives, with no file in between.
- Pasted text is kept only with its description document, never as a stored file, so there's nothing to download for it, as on the Description tab.
