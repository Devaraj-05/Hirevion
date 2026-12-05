# C8-22 to C8-28: the recruiter and admin web app, redesigned (design; owner request of 2026-12-05, approved)

## Context

The owner finds the recruiter web app "very basic". They want it rebuilt around one workflow, with "professional ui/ux and apple design":

1. Upload a job (any file format).
2. Upload resumes into that job only.
3. Rank N of them.
4. Select ranked candidates and schedule interviews (links and credentials are emailed).
5. Follow and decide the interviews.
6. Study each interview on an Evaluation page: the conversation, and proctoring (background apps, and the three-picture look-away rows).

The admin also gets a Recruiters page that only the admin can open. Everything else in the web app's UI goes.

**Owner's decisions (2026-12-05):**
- **Old pages:** delete their code from the web app; the server stays.
- **Visibility:** a recruiter sees only their own jobs; the admin sees everyone's.
- **Interview settings:** set in the Schedule dialog (the window, the length, coding, send now). There is no Templates page.
- **Evaluation page:** the AI score summary, Conversation (recording player, transcript and notes), Proctoring, and a Code tab when a coding question was asked.

**What already exists and is reused, not rebuilt:**
- **Uploads and listing:**
  - per-job resume upload, with ZIP and status polling (`src/jobs/resumes-panel.tsx`, `POST/GET /api/v1/jobs/{id}/resumes`);
  - JD upload, parse and apply (`description-panel.tsx`, core `documents/jd.py`, `jobs.apply_jd`).
- **Screening:**
  - screening and ranking (`screening/runner.request_screening`, `GET /jobs/{id}/screening-results` with cursor pages, `screening-summary` with `applications/screened/waiting`);
  - bulk actions and the assign dialog (`screening/ranking-panel.tsx`, `interviews/assign-dialog.tsx`, `POST /interviews/bulk` with `coding` and `invite`).
- **Interviews and decisions:**
  - the invitation email already carries the sign-in details (`mail/templates/*/interview_invitation` and `_interview_account`);
  - the interview list filters by `job_id` (`GET /api/v1/interviews`);
  - the stats endpoint filters by job and recruiter (`GET /api/v1/dashboard?job=&recruiter=`);
  - hiring decisions (`POST /applications/{id}/hiring-status`, which needs a reason for selected/rejected; recruiters hold `hiring.decide`).
- **Review workspace (C8-20/21, `src/review/*`):** the player and its sync, the transcript, notes, the scores summary, the code panel, and the three look-away pictures.
- **Process data:** the desktop's `PROCESS_INVENTORY` snapshots and `BLOCKED_PROCESS_DETECTED` events (`proctoring/catalogue.py`).

## The new app

**Sidebar:**
- **Jobs** (`jobs.view`), **Interviews** (`interviews.view`) and **Evaluation** (`reports.interview.view`);
- **Recruiters** (`admin.users.manage`: the admin only; the API checks it too).

The user menu keeps Account, theme and sign out. `/` lands on `/jobs`.

**Unchanged:** the auth pages, `/account`, `/forbidden`, `/platform/*` (the platform operator's console, not the admin's or recruiters'), the candidate `/portal`, the desktop app, Third-Eye, and the server's other APIs.

| Route | Content |
|---|---|
| `/jobs` | Large title, search and status filter, **Upload job**. The list shows title, reference, status, resumes, ranked, interviews and updated. The admin also sees a Recruiter column and filter. |
| `/jobs/[id]?tab=` | Header (title, reference, status, Open/Close, Edit details). Tabs: **Job Description · Resumes · Ranking · Interviews · Evaluation**, kept in the URL. |
| `/interviews?job=` | Stat tiles (Scheduled, In progress, Completed, Selected, Rejected). A job picker, then that job's candidates (the same table as the job's Interviews tab). |
| `/evaluation?job=&interview=` | Job and candidate pickers. The header has the candidate, job, date, length, score and Result. Tabs: **Summary · Conversation · Proctoring · Code** (Code only when asked). |
| `/recruiters`, `/recruiters/[id]` | Every recruiter with their figures. One recruiter's jobs and stats. Invite, deactivate and reactivate. |

## The look (impeccable + apple-design; Operate mode, code-led)

- **Process:**
  - Run `impeccable context --target recruitment-platform/src/app` once. `init` writes a short `recruitment-platform/PRODUCT.md` pointing to the PRD.
  - The direction is pinned by the owner ("professional ui/ux and apple design" plus the pages above). So there is no roll, and the surface brief's direction contract records `seed: none (pinned)` with those words.
  - Read `mode-operate.md`, then `craft-floor.md` before the first UI edit.
  - **Finish:**
    1. `impeccable detect` and `impeccable shot` at 1440, 1280 and 1024, light and dark.
    2. The finish review runs inline in this session (no background agents).
    3. The documenter step writes `recruitment-platform/DESIGN.md` from the built app.
- **World:**
  - **Ground and surfaces:** a cool neutral grouped ground (light about `#f5f5f7`; dark a near-black, never pure black), with white inset grouped cards (radius 14–16 px) and hairline separators.
  - **Colour:** one accent (system blue: `#0066cc` light, Apple's link blue, which keeps 4.5:1 on the grey ground; `#3d9bff` dark, with dark text on it). Green, orange and red appear only for statuses.
  - **Type:** the system stack (Segoe UI Variable on Windows; SF on Mac). Large titles at 28–32 px semibold with negative tracking, and tabular figures for counts and scores.
  - **Chrome:** a translucent sidebar (backdrop blur, solid under `prefers-reduced-transparency`).
  - **Components:**
    - segmented controls for tabs;
    - sheets sliding in from the right for upload, edit and details;
    - toolbars above lists;
    - 44 px rows and 20 px checkboxes;
    - empty states with one line icon and one action.
  - **Motion:** critically damped (200–280 ms ease-out, transform and opacity only), with a reduced-motion variant.
- **Where it lives:**
  - The tokens are overridden in `recruitment-platform/src/app/globals.css`, as the desktop does with its own `styles.css`. The shared `@hirevion/ui` component APIs stay as they are, so the desktop, portal and Third-Eye don't change.
  - New web-only building blocks go in `recruitment-platform/src/ui/`: `SegmentedTabs` (URL-synced), `GroupedTable` (selection, sticky header), `Pager` (25/50/100, previous/next, "1–25 of 1,000"), `StatTile`, `FileDrop`, `Sheet`, `Toolbar`, `ResultSelect`.

## Delivery: seven parts, in order

Each part follows the same routine:
- a detailed TDD plan in `docs/superpowers/plans/2026-12-05-c8-<n>-….md`;
- failing tests first;
- an ADR (0079 onwards);
- the relevant tests plus biome and tsc;
- screenshots;
- STATUS and PENDING_TASKS updated (C8 items 22–28);
- commit as Devaraj-05 (verify `git config user.name/email`; no attribution; never `--no-verify`);
- push the branch and fast-forward main.

There is no `/code-review` (owner, 2026-12-02) and no full CI until the end of the build. One subagent at a time, none in the background. Branch from `origin/main` (5aeb7c1 or newer).

### C8-22 The new look, the shell, and removing the old pages (web)

- **New look:** the world tokens, the `src/ui/` building blocks and the new sidebar and app shell. The sidebar lists only the pages that exist at each step. `/` redirects to `/jobs`.
- **Deleted now:** the pages, their `src/` modules, unit tests, e2e specs, `messages/*.json` keys, manifest entries and nav shortcuts for:
  - dashboard;
  - candidates (the list, Candidate 360, data requests);
  - questions;
  - notifications (the page and the bell);
  - reports (all of them, including analytics and pending);
  - every `admin/*` page except users, which goes in C8-28;
  - the command menu and its `g`-shortcuts.
  
  Links into deleted pages are removed (for example the report links in the review workspace).
- **Kept until replaced:**
  - the job page, restyled by the tokens until C8-24;
  - interview templates until C8-25;
  - the interviews list and interview page until C8-26;
  - the review workspace until C8-27;
  - `admin/users` until C8-28.
- **Tests:**
  - the manifest-on-disk test, the nav and sidebar tests (four items, Recruiters only with `admin.users.manage`), the app-shell test;
  - e2e: sign in, land on Jobs.

### C8-23 Server: own jobs only, job upload, more file formats, job-scoped ranking (security-critical, strongest model)

- **Recruiters see only their own jobs:**
  - **Scope:** `users.access_scope` gains `'own'` (a migration widens the CHECK). `access/scope.resource_scope` returns an own-only scope, and the existing `scope_clause` and `job_scope_clause` already reach `Job.recruiter_id` and the hiring manager's jobs, so every caller is covered: jobs, screening, interviews, review, recordings, proctoring, evaluation and the dashboard.
  - **Who gets it:** the migration sets `'own'` on users whose only role is recruiter. New recruiters get it when invited. The admin stays organisation-wide.
  - **New jobs:** `create_job` already sets `recruiter_id` to the creator.
  - **Tests:** a second recruiter can't list, open or act on the first one's job, resumes, ranking, interviews, evaluation, recordings or proctoring, and gets a 404 as today's scope misses do. The admin can. The tenant-isolation suite runs unchanged.
- **Job upload:**
  - **The route:** `POST /api/v1/jobs/import` (multipart file, Idempotency-Key, `jobs.create`, an EXPECTED row in `test_authorization_matrix.py`). In one transaction it creates a draft job titled from the file name (`documents/files.display_name`), stores the file as the job's JD, and queues the parse. It is audited as `job.imported`.
  - **Filling in the job:** when the parse succeeds, the JD consumer applies the extraction with the existing `jobs.apply_jd`, acting as the importing user. This happens only while the job is still the untouched imported draft; a person's edit since then wins.
  - **Client:** regenerate `packages/api-client`.
- **File formats (owner: "all formats ... doc, pdf etc."):**
  - **Accepted for both jobs and resumes:** PDF, DOCX, **DOC, RTF, ODT**, TXT, **Markdown, HTML**, and images (PNG, JPEG, TIFF; the JD side gains OCR). ZIP stays for resumes.
  - **Readers** (`documents/files.py` sniffing plus `documents/text.py` readers):
    - **DOC:** the OLE magic number, read with `olefile` (the only new dependency; pure Python, BSD). Our own Word 97 piece-table reader (MS-DOC: FIB → CLX → PlcPcd; CP1252 or UTF-16LE pieces) pulls the text.
    - **RTF:** `{\rtf`, read by our own control-word reader (`\uN`, `\'hh`, skipped destinations).
    - **ODT:** a ZIP whose `mimetype` entry is `application/vnd.oasis.opendocument.text`. We read `content.xml` with a safe parser and add the ODT case to the inflation check.
    - **HTML:** the stdlib parser, with script and style dropped.
  - **Safety:** macros are never run, since only text is read. Encrypted files report `unreadable`. The size limits and the malware scan are unchanged.
  - **Tests:** a synthetic `.doc` is built by a small CFB writer in the test helpers, so there are no binary fixtures of unknown origin. Plus an RTF, an ODT and an HTML file, and each of them refused when malformed.
- **Ranking a number of resumes:** `ScreenRequest` gains `count` (1–50,000). It screens the oldest *count* unranked applications of the job; it can't be combined with `application_ids`.
- **Resumes stay in their job:**
  - Screening, the ranking evidence and the interview question plan read the application's own resume (`Document.extraction` and `text` of `application.document_id`), not the person's merged `candidate.profile`. A resume uploaded for another job never changes this job's ranking or questions.
  - One person record stays internally, because it's what the candidate signs in with.
  - Tests cover the same person uploaded to two jobs with different resumes.
- **Job list figures:** `JobSummary` gains `resumes`, `ranked` and `interviews` counts.

### C8-24 The Jobs page and the job's Description and Resumes tabs (web)

- **`/jobs`:** the large title and toolbar, and **Upload job**, which opens a sheet with a drop zone.
  - **Upload:** one or many files, every format above, one job per file. Each file shows sending, then reading, then its job.
  - **Draft jobs:** a row reads "Reading the description…" until the parse fills it in.
  - **List:** a grouped table with the C8-23 counts. The admin's Recruiter column and filter.
  - **States:** empty, loading and error.
- **Job page:** the header, plus URL-synced `SegmentedTabs`.
  - **Edit details:** a sheet with title, location, experience and the skills with their importance (reusing `skill-picker.tsx`).
  - **Open / Close:** the existing status moves.
- **Job Description tab:**
  - **Reading:** a progress state while the file is read.
  - **Then:**
    - a facts row (location, work model, experience, employment type);
    - skill chips by importance;
    - the description, responsibilities and qualifications;
    - the original file (name, type, size), with download and replace.
  - **Replace:** a new file is re-read, then shows the proposed changes to apply. This reuses the description-panel logic, simplified.
- **Resumes tab:**
  - **Upload:** a drop zone for every format and ZIP, with the upload queue (three at a time, as today).
  - **Figures:** total, ready, failed and ranked.
  - **The list:** this job's resumes with the `Pager`; each shows the name, status, uploaded time, and retry when it failed.
  - **Empty state:** "Resumes you upload here are used only for this job."
- **Deleted:**
  - the `/jobs/new` page;
  - the Details tab form (replaced by the edit sheet);
  - the Candidates tab (`applications-panel`), the History tab, and the Screening settings tab and defaults form (the server defaults apply).

### C8-25 The Ranking tab and scheduling (web plus a small server change)

- **Ranking tab:**
  - **Figures:** Resumes, Ranked and **Unranked** (`screening-summary`).
  - **The rank control:** "Rank [ N ] of {unranked} resumes", where N defaults to all unranked and is capped at the unranked count. It sends `count`.
  - **Progress:** while screening runs, "Ranking 420 of 1,000…" with a live bar (the existing poll).
- **Ranked list:** a `GroupedTable` with rank, name, score, the matched and missing skills, and its interview status.
  - **Pages:** 25, 50 or 100 per page, with previous and next. This is a client-side stack of cursors over the existing cursor pages, with the total taken from `screened`.
  - **Details:** a row opens the existing evidence sheet, restyled.
  - **Selection:** checkboxes with select-all on the page, and a selection bar: "{n} selected · Schedule interviews".
- **Schedule dialog (replaces the template picker):**
  - **Settings:** the window (opens and closes), the length (15–90 min), the coding question (off, or on with language, minutes and level, from C8-11), and "Send invitations now" (on by default).
  - **Sending:** it calls `POST /interviews/bulk`. A summary shows how many were scheduled and invited, and any skipped with the reason in words.
  - **Invitations:** they carry the link and the sign-in details (existing emails, checked in the run).
- **Server:**
  - `AssignBody` gains `duration_minutes` (15–90), which overrides the template's length.
  - With no template given and none on the job, the server uses the organisation's standard template. It is created on first use from the interview defaults (`interviews/assignment.py`, replacing today's `no-template` skip).
  - Tests for both.
- **Deleted:** the `interviews/templates/*` pages and the template form, table and defaults UI.

### C8-26 Interviews: the job's tab and the Interviews page (web plus the list's fields)

- **Server:** `InterviewSummary` gains `hiring_status`, `overall_score` and `recommendation` (from the latest completed evaluation), joined in `interviews/assigned.py`'s list.
- **The shared `InterviewsTable`:** candidate (name and email), the window, the interview status pill, the score, and **Result**. The table pages with the `Pager`.
  - **Result:** a dropdown with Pending, Selected and Rejected (with Hold and Additional review as secondary choices). Choosing Selected or Rejected opens a one-line reason popover, as the audit rule requires. Selected is offered only after the interview.
  - **Row menu:** Resend invitation, Reschedule, Cancel and Open evaluation.
- **The job's Interviews tab:** this table for the job.
- **The `/interviews` page:**
  - **Stat tiles** from `/api/v1/dashboard`, scoped to the reader: all jobs, or the chosen job. Missing counts are added to its response.
  - **The job picker:** a searchable menu of the reader's jobs, kept in `?job=`, then the table. With no job chosen it shows "Choose a job to see its candidates".
- **Deleted:** the old interviews list (its status-group tabs), the `/interviews/[id]` page and the monitoring panel.

### C8-27 The Evaluation page and the job's Evaluation tab (web plus one endpoint)

- **Server:** `GET /api/v1/interviews/{id}/proctoring/applications` (`reports.proctoring.view`, in scope, an EXPECTED matrix row).
  - **The data:** it folds the interview's `PROCESS_INVENTORY` snapshots and `BLOCKED_PROCESS_DETECTED` events into one row per app: name, first seen (opened, or "already running" when in the first snapshot), closed at (when it disappeared before the end), how long it was open, whether it had a window, and whether it was blocked.
  - **Privacy:** no window titles.
  - **Tests:** opened, closed, reopened, blocked, and an empty inventory.
- **`/evaluation`:**
  - **Pickers:** the job, then the candidate (that job's finished interviews, with date and score). The page is reachable from the job's Interviews and Evaluation tabs and from `/interviews` (`?job=&interview=`).
  - **The header:** the candidate, job, date, length, score with its band, the recommendation, and the Result dropdown.
- **Tabs:**
  - **Summary:** the AI scores (overall, per skill, strengths and gaps, recommendation), reusing `interview-summary`, `scores-panel` and `evaluation-card` restyled.
  - **Conversation:** the recording player with its view switch (C8-21 `player.tsx`), the full transcript following it, and the notes panel beside it.
  - **Proctoring:**
    - **Background applications:** a grouped list showing each app with when it was opened and closed and how long. Blocked apps are marked with a red badge and text.
    - **Footage:** one row per look-away. Each row shows the time, the direction (left, right, up, down) and its duration, then **Screen · Main camera · Side camera** as three 16:9 tiles. Each tile has its label and a "not captured" state, and opens a lightbox. The pictures come from the C8-20 evidence.
  - **Code:** shown only when the interview had a coding question (C8-11 code panel).
- **The job's Evaluation tab:** the job's finished interviews (candidate, date, score, recommendation, result). A row opens `/evaluation`.
- **Deleted:**
  - the `/interviews/[id]/review` route and the review parts not reused: the hiring panel's ratings, the screening panel, the export card and the candidate-report card.
  - `src/review/*` keeps only what the Evaluation page uses. The server keeps the exports and release APIs.

### C8-28 The admin's Recruiters page (web plus one endpoint)

- **Server:** `GET /api/v1/admin/recruiters` (`admin.users.manage`, an EXPECTED row).
  - **The rows:** every user holding the recruiter role, with status (active, invited, deactivated), last sign-in, and their jobs (open and total by `recruiter_id`).
  - **The figures:** resumes, ranked, interviews scheduled and completed, selected and rejected. They are computed in one grouped query.
  - **One recruiter:** the detail reuses the jobs list with `recruiter` and `/dashboard?recruiter=`.
- **`/recruiters`:**
  - **The page:** stat tiles for the organisation, and a recruiter table with search and status filter.
  - **Invite recruiter:** a sheet that uses the existing admin user invite with the recruiter role, so the new user gets `'own'` scope.
  - **Deactivate and reactivate:** the existing user status routes.
- **`/recruiters/[id]`:** the recruiter's figures and their jobs; each job opens the job page, which the admin may open.
- **Deleted:** `admin/users` and every remaining `src/admin` module not used by the Recruiters page.
- **Tests:** a recruiter gets a 403 on the API and the forbidden page on the route.

## Global constraints (every part)

- **Repo rules:**
  - CLAUDE.md is read-only; never read or print `.env`;
  - synthetic data only;
  - never commit `recruitment-platform/AGENTS.md`;
  - read Next's own docs in `node_modules/next/dist/docs/` before using a Next API (AGENTS.md).
- **Server:**
  - MASTER §13: RFC 9457 errors, RLS on any new table, audit of the new actions, OpenAPI client regenerated;
  - new routes use `requires(...)` and get an authorization-matrix row;
  - OTel stays under 1.45; check `uv.lock` diffs when adding `olefile`.
- **Web:**
  - WCAG 2.2 AA (contrast on both themes, visible focus, labelled icon buttons, status in text as well as colour, 44 px targets);
  - p95 UI under 200 ms;
  - every list has its empty, loading and error states;
  - both locales (`en-US`, `en-IN`) get every string;
  - biome's `noJsxLiterals` holds.
- **Known consequences of the owner's "delete" choice, recorded in each ADR:**
  - The PRD features whose web UI goes away keep their server APIs: Candidate 360, data requests (DPDP), the question library, reports and exports, analytics, notifications, the admin settings and the platform's ATS integrations.
  - The admin can no longer change those settings from the web app; the server defaults apply.

## Verification

- **Server, per part:**
  - `uv run pytest -x -q <changed test paths>`, with `uv run hv up`, `POSTGRES_PORT=15432` and `VALKEY_PORT=16379`;
  - the scope and authorization-matrix tests for every new or changed route;
  - ruff and mypy on the changed packages.
- **Web, per part:**
  - `pnpm vitest run <changed files>`, `pnpm exec tsc --noEmit` and `pnpm exec biome check`;
  - the touched e2e specs (`pnpm --filter recruitment-platform e2e -- <spec>`).
- **Live, on the local stack** (API and `next start`, `https://app.hirevion.localhost`):
  - **As a recruiter:**
    1. Upload a DOC job and a PDF job; each fills in.
    2. Upload 30 synthetic resumes (PDF, DOCX, DOC, RTF, a ZIP) into job 1; they don't appear in job 2.
    3. Rank 10 of 30. "Unranked: 20" shows, and paging works at 25, 50 and 100.
    4. Select 3 and schedule; the emails in Mailpit carry the link and sign-in details.
    5. The job's Interviews tab lists them, and Result → Rejected asks for a reason and saves.
    6. `/interviews` shows the stats and the job filter.
    7. `/evaluation` opens the earlier finished interview `01a23f5a-…`: Summary, Conversation, Proctoring (apps and the three-picture rows) and Code.
  - **As a second recruiter:** none of it is visible.
  - **As the admin:** `/recruiters` shows both recruiters with their figures, and invite works.
- **Screenshots:** `impeccable shot` of every page, at 1440, 1280 and 1024, light and dark. Check for horizontal overflow and text cut off in a card, review the screenshots inline, and fix before each part lands.
- **End of the build:** the full `bash scripts/ci-local.sh --all` (owner's rule), then the owner's own run.
