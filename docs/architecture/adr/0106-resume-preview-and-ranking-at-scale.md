# ADR-0106: Opening a resume, and ranking at scale

- **Status:** Accepted
- **Date:** 2026-12-22
- **Request:** findings W4 and W5 of the UI review of 2026-12-18, approved by the owner.
- **Builds on:** ADR-0014 (resource scope), ADR-0015 (documents), ADR-0016 (screening), ADR-0082 and ADR-0098 (the Ranking tab).

## Context

- **W4:** a recruiter could never open a resume. The API had an audited download, but the web app never linked it. Recruiters chose people from an AI's quotes alone.
- **W5:** ranking meant ticking boxes, at most 100 a page and 500 a run. The ranked list had no search and about 20 numbers above it, and the bar for chosen candidates sat above the list, moved it and scrolled away. The schedule dialog didn't say who was being scheduled or in which time zone, and nobody could be rejected or shortlisted in bulk.
- **The risk in W4:** a resume is a file a stranger wrote, full of personal data. A PDF can carry JavaScript and links, an HTML resume is a web page, and the decoders that read them are native code.

## Decision

### The preview shows a drawing, never the file

`GET /api/v1/documents/{document_id}/preview?page=1` answers with JSON:

- **pages:** up to three pages from `page`, each drawn on the server and sent as a new JPEG in a `data:` URL, with `next_page` to go on. This is for PDFs, images and TIFF frames.
- **text:** the text the pipeline already read (identity numbers masked, hidden instructions removed). It is the whole preview for Word, RTF, OpenDocument, HTML and text files, and the accessible version of the drawn ones.

So there is no response the browser could open as a document of ours: the type is `application/json` with `nosniff` and `no-store`. The web app puts the pictures in `<img>` and the text in a text node. It has no iframe, object or embed, and its Content-Security-Policy is unchanged.

**Considered and rejected:**

- **The PDF in an iframe from a signed storage link.** Chrome doesn't show PDFs in a sandboxed frame, so the sandbox would have to go. It would also need `frame-src`, and the link would work for anyone who had it until it expired.
- **pdf.js in the page.** A new dependency that parses hostile files inside our own origin.
- **Drawing in the pipeline and storing the pictures.** That is a second copy of personal data to retain and erase, for resumes mostly never opened.

### Drawing is done in a process of its own

`documents/preview.py` starts `documents/drawing.py` for each request (`python -I -m`), and:

- gives it the file on standard input and only `PATH` and `SYSTEMROOT` of the environment, so none of the server's secrets are in its environment;
- kills it after 20 seconds, and limits its memory to 1 GB where the system can (not Windows);
- draws at most two at a time. Pictures are at most 1,754 px on a side, and an image over 25 megapixels isn't decoded.

If it crashes, hangs or refuses the file, the answer has no pages and the reader gets the text. **This is not a full sandbox:** the process runs as the same system user, so it could still reach files and the network.

### Who may open what

- **Permission:** `candidates.view`, with its own row in the authorisation matrix.
- **Tenant and scope:** row-level security, then the job's resource scope. Out of reach is the same 404 as missing. The download now answers the same way.
- **Clean files only:** the download's rule, now shared. Quarantined, unscanned and never-scanned files are refused (409). The bytes read must also match the SHA-256 taken at upload, or the answer is `file-changed`.
- **Audit:** `candidate.resume_viewed`, with the reader, the document, the candidate's id and the first page, is committed before anything is drawn. Asking for more pages is recorded too. A refusal isn't recorded as an opening.
- **Short-lived access:** there is no link at all. Every request is checked with the reader's session, so access ends with it. The download keeps its 5-minute signed link, as an attachment.
- **`viewable`** on a listed resume says whether it opens, so the web app doesn't repeat the rule.

### Blind screening

Blind screening hides the name from the AI only (ADR-0016). A reader with `candidates.view` already sees names, emails and phone numbers on a blind job, so the preview reveals no identity that is hidden from them, and it isn't refused. A test pins this. **If names are ever hidden from people too, the preview and the download must refuse for them**: a drawing of a resume can't be blinded reliably.

A resume can still show what the app doesn't (a photo, age or marital status). That was already so for the download, and it is a matter for the organisation's hiring practice.

### Ranking at scale

- **"Rank the next N" and "Rank all N"** use the API's existing `count` (oldest uploads first). N starts at 25. Picking by hand stays, behind "Choose resumes yourself".
- **Search:** `q` on the ranked results finds part of a name or email, or a phone number, within the filters. Each person keeps their rank. It is in the URL.
- **One band of counts,** on the bucket control. The figures and the match-category counts are gone; each row still shows its category.
- **One-line rows.** Below 1280 px, experience, skills and interview drop out, so names aren't cut. The headline moved to the evaluation sheet.
- **The selection bar** is `.chrome` at the bottom of the window: "3 chosen", Clear, Reject…, Shortlist, Schedule interviews.
- **Bulk decisions** use the existing actions API, which does all of a request or none of it. People with an interview scheduled or under way would make it refuse everyone, so the dialog names them and leaves them out. Rejecting always needs a reason; shortlisting needs one only against the ranking.
- **Limits:** 200 for scheduling and 500 for a decision, as the API has them, said in the bar.
- **The schedule dialog** lists everyone by name, each removable, and names the reader's time zone.

No migration.

## Consequences

- Recruiters read the source document next to the AI's view of it, and every reading is on record.
- An opening costs a short-lived process on the API server, and the pages count towards the response size.
- Word files are shown as text; their layout needs the download.
- The drawing process could be confined further (its own user, no network) when the deployment is designed.
