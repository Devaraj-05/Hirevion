# C8-23 Server: own jobs only, job upload, more file formats, job-scoped ranking: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the server half of the owner's 2026-12-05 workflow.
- A recruiter (agency recruiter or hiring manager) sees only their own jobs and everything under them; the admin sees everyone's.
- A job can be created from one uploaded file in any common format, and is filled in when the file is read.
- Resumes are read from the same formats.
- A recruiter can rank a chosen number of a job's resumes.
- A job's ranking and interview questions come from the resume uploaded to that job only.
- The jobs list carries each job's counts.

**Architecture:** the existing resource scope (ADR-0014) gains a third value, `own`, which every scoped query already handles (it is a team scope with no teams). Job import is the existing create-job and JD-file paths in one transaction; the documents consumer applies the parse to the untouched imported draft. The readers sit in `documents/files.py` (sniffing) and `documents/text.py` (text and hidden text).

**Design:** `docs/superpowers/specs/2026-12-05-c8-22-web-redesign-design.md` (C8-23). **Decision:** ADR-0080.

## Global Constraints

- **Security-critical:** every route under a job or an interview keeps answering 404 outside the reader's scope. The tenant-isolation suite (`test_rls.py`) runs unchanged.
- **MASTER §13:** RFC 9457 errors; the new route has `requires(...)` and an EXPECTED row; new audit actions are recorded and tested; the OpenAPI client is regenerated.
- **Dependencies:** `olefile` is the only new package (pure Python, BSD). `lxml` is already installed through python-docx, and is declared now that core imports it. OpenTelemetry stays below 1.45.
- **Files:** no binary fixtures. A `.doc` is built in the tests by a small compound-file writer.
- **Local gate:** only the changed files' tests, plus ruff and mypy on the changed packages (owner, 2026-11-24). No code review (owner, 2026-12-02).

## Tasks

### Task 1: Own scope

- [ ] **Step 1 (tests first):**
  - `core/tests/db/test_scope.py`: an `own` user reaches only rows they own or are assigned to, and `resource_scope` reports it.
  - `core/tests/db/test_users_admin.py`: inviting a recruiter or hiring manager (not an admin) gives `own` unless the inviter chooses; the admin stays organisation-wide.
  - `api/tests/test_own_scope_api.py`: two own-scoped recruiters and a reviewed interview on the first one's job.
    - Every GET route with a job, interview, application, candidate or document id that the owner can read answers 403 or 404 to the other recruiter.
    - The lists (jobs, interviews, the dashboard) leave it out.
    - The mutations (edit, status, JD, resumes, screen, schedule, hiring decision) are refused.
    - The admin reads it all.
- [ ] **Step 2:** Migration `0033`:
  - widen `ck_users_access_scope` to `own`;
  - set `own` on organisation-wide users who hold the recruiter or hiring-manager role and not the admin role;
  - add `documents.embedding` (Task 5).
  - Update the models to match.
- [ ] **Step 3:** `access/scope.py`: `own` → `ResourceScope(organization_wide=False, team_ids=∅)`.
  - **Invitations:** `access/users.py` defaults the scope from the invited roles (`default_scope`).
  - **API:** the schemas accept `own`.
  - **Seeds:** the bootstrap marks its recruiter and hiring-manager seeds `own`.

### Task 2: File formats

- [ ] **Step 1 (tests first):** `core/tests/test_documents_formats.py`, with a compound-file writer and a Word 97 builder in `core/tests/doc_builder.py`.
  - **Sniffing:** a DOC, an RTF, an ODT and an HTML file are each recognised; another OLE file (not Word) is refused; an encrypted DOC reads as `unreadable`.
  - **Text:** each reader returns the visible text in order.
    - DOC: compressed and Unicode pieces, fields (result kept, code dropped), cells.
    - RTF: `\uN`, `\'hh`, skipped destinations, `\par`.
    - ODT: paragraphs, headings, spaces, tabs, a table.
    - HTML: script and style dropped, blocks on their own lines.
  - **Hidden text** is kept apart:
    - DOC: the vanish property;
    - RTF: `\v`;
    - ODT: `text:display="none"` and the hidden elements;
    - HTML: `hidden`, `display:none`.
  - **Refusals:** a malformed file of each kind reads as `unreadable`; an ODT that inflates past the limit is refused.
  - **JD:** a JD image goes to OCR.
- [ ] **Step 2:** `files.py`:
  - the kinds `doc`, `rtf`, `odt` and `html`;
  - `RESUME_KINDS` and the JD types widened;
  - ODT in the inflation check.
- [ ] **Step 3:** `text.py`: the four readers. `intake.py`: content types and the rejection texts. `pipeline._read`: OCR for JD images and scanned JD pages too.

### Task 3: Job upload

- [ ] **Step 1 (tests first):** `api/tests/test_jobs_api.py`:
  - **The route:** `POST /jobs/import` with a DOCX returns 201 with a draft job titled from the file name, its JD document `uploaded`, one `job.imported` audit entry, and idempotency.
  - **Refusals:** a refused file creates no job.
  - **After the parse**, the job is filled in: title, skills by importance, experience, responsibilities and description, as version 2 ("jd-applied").
  - **No auto-fill** when someone edited the job first, or for a JD uploaded to an ordinary job.
- [ ] **Step 2:** `jobs.import_job` (core).
  - `create_job` takes the version's reason.
  - The title comes from the file name's stem.
  - It calls `intake.submit_jd_file`, then the audit.
- [ ] **Step 3:** `pipeline._process_jd` applies the extraction under a savepoint when the job is the untouched imported draft (version 1, reason `imported`, still a draft, no JD applied), acting as the importer. A refusal leaves it for the recruiter.
- [ ] **Step 4:** The route, the EXPECTED row, and `job.imported` in the audit-coverage map.

### Task 4: Ranking a number of resumes

- [ ] **Step 1 (tests first):** `api/tests/test_screening_api.py`.
  - `count: 2` queues the two oldest parsed, unscreened applications.
  - `count` with `application_ids` is a 422.
  - `count: 0` and `count: 50001` are 422s.
- [ ] **Step 2:** `ScreenRequest.count` (1–50,000, exclusive with `application_ids`); `runner.request_screening(count=)`.

### Task 5: Each job reads its own resume

- [ ] **Step 1 (tests first):**
  - `core/tests/db/test_screening.py`: one person uploaded to two jobs with different resumes; each job's screening sees its own resume's skills, experience and embedding, whichever came last.
  - `core/tests/db/` context test: the interview's profile is its application's resume.
- [ ] **Step 2:** `candidates/resumes.py`: `resume_profile(document)` and `resume_skills(session, profile)` (shared with `profiles._replace_skills`).
  - **Screening:** the engine screens from the application's document: profile, skills, fingerprint and embedding.
  - **Interviews:** `engine/context.py` and `interviews/plan.py` read the interview's application resume.
  - **The pipeline:** it keeps each resume's embedding on its document (`_save_resume`, `_reuse_copy`).

### Task 6: The jobs list's counts

- [ ] **Step 1 (tests first):** the list's `resumes`, `ranked` and `interviews` per job (archives not counted; cancelled interviews not counted).
- [ ] **Step 2:** `JobSummary` gains the three counts, from three grouped queries over the page's jobs.

### Task 7: Client, checks, documents

- [ ] Regenerate `packages/api-client`.
- [ ] Run ruff and mypy on `backend/core` and `backend/api`, the changed tests, `test_authorization_matrix.py`, `test_models_match_migrations.py` and `test_rls.py`.
- [ ] Write ADR-0080 and update the ADR README, STATUS and PENDING_TASKS.
