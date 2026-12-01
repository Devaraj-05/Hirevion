# ADR-0056: Retention, legal holds and data-subject requests

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D5-1 (the first part of SP-22: administration and governance)
- **Request:** the product owner, 2026-11-26: "implement D5".

## Context

- **What PRD §84 asks:** retention configurable per organisation, with example classes:
  - screen, camera and third-eye recordings, and raw proctoring events, 90 days;
  - interview reports, 1 year;
  - audit logs, "1 year+".
- **What PRD §83 asks:** the data rights.
- **What the portal already does (A3):** it records candidates' data-access and data-erasure requests, but recruiters carried them out by hand.
- **SP-22's exit criteria:**
  - retention deletes expired data while respecting legal holds;
  - every deletion is audited;
  - the data-subject export bundle is complete;
  - every policy change is audited.
- **Constraints already in place:**
  - the app's database role has no DELETE on most tables (privacy by default);
  - the audit log is append-only and hash-chained (migration 0002's trigger).

## Decision

- **Policy:**
  - `organization_settings.retention` holds days per class. The six classes default to §84's examples: 90, 90, 90, 90, 365 and 365.
  - Days are whole, from 1 to 3,650. Audit logs can't go under 365.
  - `PUT /organization/retention` (`admin.retention.manage`) audits the values before and after.
- **Sweep** (`hirevion_core.governance.retention`, a worker every 6 hours over the active organisations through the `retention_organizations()` security-definer function, like the scheduler's):
  - **Recordings:** each recording class counts from the end of the interview. Screen is `screen-*`; camera and audio are `camera`, `mic` and the egress conversation audio; third eye is `third-eye-*`. A recording's assembled file, timeline and segments go with its rows.
  - **Proctoring events** count from their start; evidence files go first, then the events (evidence and reviews cascade).
  - **Stored report files** count from when they were made.
  - **Batches and audit:** one batch per class per run, so a backlog drains over a few runs. Every deletion is audited as `retention.deleted` per interview (or per report file), with the class and counts.
  - **Audit logs:** never deleted. Pruning would break the hash chain, and §84 asks for "1 year+".
- **Legal holds** (`legal_holds`, row-level security like every tenant table):
  - A hold on a candidate covers all their interviews; a hold on an interview covers that interview.
  - They are placed and released with a reason, both audited, and a released hold stays as a record.
  - Covered data is skipped by the sweep and blocks erasure (409 `legal-hold`).
- **Export** (`GET /candidates/{id}/data-export`, `candidates.requests.manage`, audited):
  - **What's in it:** one JSON document of every row tied to the candidate. The tables are found from the schema itself: the candidate row, and every table with a `candidate_id`, an `application_id` of theirs or an `interview_id` of theirs. A table added later is exported without anyone remembering it, and a test checks the walk covers the schema.
  - **What's left out:** secrets (token, device and password hashes) and the resume's embedding vector.
  - **Files:** listed with their path, size and SHA-256, and fetched through the app's audited downloads.
- **Erasure** (`POST /candidates/{id}/erase`, `admin.retention.manage` with a confirmed password):
  - Files go first: listed ones, then everything under the candidate's and their interviews' storage folders (`StorageService.delete_prefix`). Then the candidate row goes, and every key to it cascades.
  - A failure leaves rows to try again, never orphan files.
  - **Audit:** the audit log keeps the ids and counts, not the person's details.
- **DELETE grants:** given to the app only on what retention and erasure remove: `recordings`, `recording_segments`, `proctor_events`, `proctor_evidence`, `report_exports`, `documents` and `candidates` (migration 0026).
- **From the review (2026-12-01):**
  - **Holds and erasure can't race:** placing a hold and erasing both lock the candidate's row first, and a unique partial index allows one active hold per subject.
  - **Held rows are left out in SQL before a batch's limit,** so a large held backlog can't stall the sweep for everyone else.
  - **Documents don't cascade from the candidate:** erasure unlinks and deletes them explicitly before the candidate row.
  - **The export also walks `account_id`** (portal sessions and devices).
  - **Request references:** erasure records the references of the requests it fulfilled in its audit entry, because the request rows go with the candidate.
  - **Report files only:** the "interview reports" class is labelled "Stored report files", which is what it deletes.
- **Web:**
  - Administration → Retention has the six periods and the legal holds (place, list, release with a reason).
  - Candidates → Requests offers "Download data" on a data-access request, and "Erase data" on a data-erasure request. Erasure is for `admin.retention.manage` only, with a confirmation and the password step-up.

## Consequences

- SP-22's retention, hold and data-subject criteria are met and tested on a desktop run's seed (`test_governance.py`, `test_governance_api.py`).
- **Interviews themselves stay:** answers, transcripts, evaluations and scores aren't a §84 class. They go only with an erasure. If an organisation wants them on a clock too, it is a new class.
- **What the audit log can hold after an erasure:** the audit details of earlier actions can still name the person (an email in an invitation's audit, for example). The append-only chain can't be edited. Anonymising earlier audit details would need a keyed pseudonym in those entries from the start, which is recorded as an open item.
- **Later parts:**
  - D5-2: the proctoring policy editor and the platform's app catalogue.
  - D5-3: AI configuration, usage, cost and quotas.
  - D5-4: branding, the audit viewer, platform health and security settings, and localisation packs.
