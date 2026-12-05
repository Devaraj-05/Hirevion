# ADR-0080: Recruiters see only their own jobs; jobs come from a file in any common format; each job ranks its own resumes

- **Status:** Accepted (C8-23)
- **Date:** 2026-12-05
- **Sub-project:** C8-23, the server part of the web app redesign (C8-22 to C8-28; ADR-0079)
- **Request:** the product owner, 2026-12-05:
  - upload a job, then upload resumes "into that job only", rank N of them, and schedule;
  - accept "all formats ... doc, pdf etc.".
- **The owner's choices:**
  - a recruiter sees only their own jobs, and the admin sees everyone's;
  - "recruiters" may be agency recruiters or hiring managers.
- **Plan:** `docs/superpowers/plans/2026-12-05-c8-23-own-jobs-import-formats.md`.

## Context

- **Visibility:** the resource scope (ADR-0014) knew two reaches. A user saw the whole organisation, or their teams' work and their own. Every recruiter was seeded organisation-wide, so any recruiter could open any job, its resumes, its ranking and its interviews.
- **Making a job:** a job was made from a form, and a description file was a second step that waited for review.
- **File types:** the readers took PDF, DOCX, text and (for resumes) images.
- **Ranking:** screening ran on all of a job's applications at once.
- **Which resume was read:** screening and the interview's question plan read the person's merged record (`Candidate.profile`), which holds whichever resume was parsed last. With one person uploaded to two jobs, the second resume changed the first job's ranking and questions.

## Decision

1. **An `own` access scope.**
   - **The column:** `users.access_scope` gains `'own'` (migration 0033). `resource_scope` gives an own-scoped user no organisation-wide reach and no teams.
   - **What it reaches:** the existing `scope_clause` then covers only rows the user owns or is assigned to. For jobs that means `recruiter_id` (owner) or `hiring_manager_id` (assigned).
   - **Who gets it:**
     - The migration moves users who hold recruiter or hiring manager, and neither org_admin nor super_admin, from `organization` to `own`.
     - An invitation without an explicit scope takes it from the roles (`default_scope`), and the seeds do the same.
   - **Interviews follow their job** (`interview_scope_clause`), so a hiring manager sees the interviews of the jobs they manage, not only the ones they scheduled.
   - **A sweep test** (`test_own_scope_api.py`) asks every readable GET route, as a second own-scoped recruiter, for the first recruiter's resources. Each answer must be 403 or 404, and the admin's 200.
   - **It found one leak, now fixed:** the candidate data export (`GET /candidates/{id}/data-export`) didn't check the reader's scope.
2. **A job from a file: `POST /api/v1/jobs/import`.**
   - **The request:** multipart, `jobs.create`, Idempotency-Key, 201.
   - **In one transaction it:**
     - creates a draft job titled from the file's name (`Senior Python Engineer.docx` becomes "Senior Python Engineer");
     - stores the file as the job's description and queues it to be read;
     - audits `job.imported` (first version `imported`).
   - **A refused file leaves no job.**
   - **Filling in the job (`jobs.fill_imported_job`):** when the description has been read, the JD consumer applies what it found with `apply_jd`, acting as the uploader. That covers the title, the skills (required, then preferred), experience, location, work model, responsibilities, qualifications, domain and the description text. The job reaches version 2, `jd-applied`.
   - **Only the untouched draft fills itself in:** version 1, first version `imported`, still a draft, nothing applied, and this file the latest description. Once a person has edited the job, the description waits for review as any other does. An apply that fails validation is rolled back to a savepoint and also left for review.
3. **More file formats, for jobs and resumes alike.**
   - **Accepted:** PDF, DOCX, DOC (Word 97-2003), RTF, ODT, HTML, text (Markdown included), and PNG/JPEG/TIFF images. A job description image is read by OCR (`jd.ocr`), as resumes already were. ZIP stays for resumes.
   - **Detection is by content, not by name** (`documents/files.sniff`):
     - **DOC:** a compound file holding a `WordDocument` stream.
     - **ODT:** a ZIP whose `mimetype` entry is `application/vnd.oasis.opendocument.text`.
     - **RTF:** `{\rtf`.
     - **HTML:** a document that opens with a tag or doctype.
     - **Text:** anything else that is UTF-8. Other compound files (workbooks, mail) are refused as unsupported.
   - **The readers (`documents/office.py`)** return the visible text and keep hidden text apart, as the DOCX and PDF readers do (master plan §3.2(3)), so the injection flags still see it.
     - **DOC:** our own Word 97 reader (MS-DOC: FIB → CLX piece table, CP1252 or UTF-16LE pieces). `olefile` (BSD, pure Python) is the only new dependency.
       - Field codes are dropped and their results kept; table cells become tabs.
       - Text formatted hidden or below 3 pt goes to the hidden text.
     - **RTF:** our own control-word reader (`\uN` with its fallback, `\'hh` in the document's code page, skipped destinations). `\v` text is hidden. Nesting deeper than 1,000 is `unreadable`.
     - **ODT:** `content.xml` through lxml, with entities, the network and DTDs off. Styles with `text:display="none"`, hidden text and paragraphs are hidden; annotations and tracked deletions are skipped.
     - **HTML:** the standard library parser. Script, style and head are dropped, and the title goes to the metadata. Text hidden by attribute or inline style (`display:none`, `visibility:hidden`, zero size or opacity) goes to the hidden text.
   - **Safety:**
     - Macros are never run (only text is read).
     - An encrypted Word file or encrypted Office package is `unreadable`.
     - ODT is added to the inflation check.
     - Size limits and the malware scan are unchanged.
     - HTML downloads are served as attachments.
   - **Test files** are built by small writers in the tests (`office_files.py`: a compound-file writer, a Word 97 builder, an ODT builder), so no binary fixtures of unknown origin are committed.
4. **Rank N: `ScreenRequest.count`** (1–50,000).
   - **What it queues:** the oldest *count* applications of the job that are parsed and have no screening result.
   - **Limits:** it can't be combined with `application_ids` (422). The audit entry records the count.
5. **Each job reads the resume uploaded to it** (`candidates/resumes.py`).
   - **Screening** reads the application's resume: the profile from `Document.extraction`, its skills resolved as the person's record resolves them, and the resume's own embedding (`documents.embedding`, stored by the pipeline and copied for an exact duplicate).
     - The cache fingerprint is taken from that resume.
     - An application whose resume has no parsed profile (made before this change, or by hand) reads the person's record as before.
   - **The interview** reads the interview's application's resume: the context's profile and experience, and the question plan's resume text.
   - **The person's record still holds the latest resume.** It is used for what is about the person rather than one job: the name, contact details, sign-in and the question library's candidate-specific generation.
6. **The job list says where each job stands.** `JobSummary` gains:
   - `resumes`: resume documents, so a ZIP counts as the resumes in it;
   - `ranked`: applications with a screening result;
   - `interviews`: interviews not cancelled.
   
   They come from three grouped queries per page. `JobResponse` no longer extends `JobSummary`; both extend `JobBase`.

## Consequences

- **Visibility:**
  - An agency recruiter or hiring manager sees only their own jobs and what hangs off them: resumes, ranking, interviews, reviews, recordings, proctoring and the dashboard's figures.
  - **The admin still sees everything,** and can widen a user's scope on the Users page (C8-28 replaces it). The web's access choice now offers "Only their own work".
  - **The person's record is shared across jobs.** A recruiter who has their own application for the same person can open that person's record, but sees only their own jobs' applications under it.
- **Job upload:**
  - **Every job file is read by the AI,** as job descriptions already were (the JD prompt, `jd.ocr` for images).
  - **The import is one request per file;** the web sends several in turn (C8-24).
- **File formats:**
  - **The Word 97 reader** handles the common, unencrypted case, reading through the piece table as Word does. Anything it can't follow is `unreadable` rather than guessed.
  - **White-on-white text in a .doc is not hidden text** (there is no background to compare against). The injection redaction still applies to all text.
- **Ranking:**
  - **Rank N twice while the first is running** may queue the same oldest applications again. Their results are reused, so it costs no AI call.
  - **Stages under partial ranking:** applications become `ranked` only when nobody in the job is waiting, so after "rank 10 of 30" the ten keep the stage `screened`. They do have their rank numbers, and the list orders by them.
- **Re-screening:** a job's applications made with a parsed resume are fingerprinted from that resume now. Their first screening after this change is a fresh one, not a reused result.
