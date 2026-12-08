# ADR-0089: Upload job opens the file manager, scheduling opens a draft job, and email goes through any free SMTP account

- **Status:** Accepted (C8-30)
- **Date:** 2026-12-08
- **Amends:** ADR-0081 (the Jobs page's Upload job button) and ADR-0082 (the Schedule dialog).
- **Request (owner, 2026-12-08, after the first run of the redesign):**
  1. "when i click on upload a job it is opening another side panel view it is not opening the file manager"
  2. "why im unable to schedule the interview for the candidates. the schedule should be sent real interview email to the candidate. email is implemented. first we can send through the smtp. no paid services."

## Context

- **Upload job** opened a sheet with a drop zone; a second click, on "Choose files", opened the file manager.
- **Scheduling:** an uploaded job starts as a draft, and the server only gives interviews to open jobs (`interviews/assignment.py`: `job-not-open`). Nothing on the Ranking tab said so: the dialog sent the request and every candidate came back as "applied to a job that isn't open". Opening the job is a separate button on its header.
- **Email:** the mail worker already sends over SMTP with STARTTLS and a sign-in (`HV_SMTP_*`, ADR-0013); locally it points at Mailpit, which keeps every message. Nothing said how to send to real inboxes, or how to check the settings without inviting a candidate.

## Decision

- **Upload job opens the file manager.**
  - The button (in the header and in the empty list) clicks a hidden file input. The files chosen open the sheet, which sends each one and follows it as before.
  - Closing the file manager without a choice changes nothing.
  - The sheet keeps its drop zone and "Choose files" for adding more.
  - The header's button and the list's sheet are separate components; a module-level hand-over carries the chosen files from one to the other.
- **Scheduling opens a draft job first.**
  - The Ranking tab passes the job's status to the Schedule dialog.
  - **Draft:** the dialog says "This job is a draft. Interviews are only for open jobs, so it will be opened first." Its button reads "Open job, schedule and invite" (or "Open job and schedule"). It opens the job, then schedules.
  - **Paused:** the same, with "Resume".
  - **Opening refused** (a job without a title, a description or a required skill: `job-incomplete`): that refusal is shown and nothing is scheduled.
  - **Closed or archived,** or a reader without `jobs.create`: the dialog says why and its button is disabled.
  - The server's rule is unchanged; the API still checks both steps.
- **Real email over any SMTP account, free.**
  - No code path changes. `.env.example` names `HV_SMTP_USERNAME`, `HV_SMTP_PASSWORD` and `HV_SMTP_STARTTLS` (`false`, so `hv env-sync` adds a value that parses).
  - It also gives Gmail's settings: `smtp.gmail.com:587`, STARTTLS, an app password, and the same address in `HV_MAIL_FROM`.
  - `uv run hv mail-test <address>` sends one email through those settings. It says where the email went (host, port, TLS, the account and the sender, never the password). A refused sign-in is explained as a missing app password, and an unreachable server is reported as such.

## Consequences

- The owner's workflow is one click shorter at both ends: pick the files at once, and schedule without first finding Open.
- With real SMTP settings, invitations reach the addresses read from the resumes. The runbook says to test with resumes carrying your own addresses.
- Gmail's free accounts send about 500 emails a day, which is enough for local and pilot use. A provider for volume is a deployment choice (`HV_SMTP_*` only).
