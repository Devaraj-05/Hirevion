# ADR-0070: The §107 golden path on the mock, and the §105 status

- **Status:** Accepted (D7-5)
- **Date:** 2026-12-02
- **Sub-project:** D7-5 (SP-23: production hardening, acceptance)
- **Request:** the product owner, 2026-12-01: "continue with D6-2 then D6-3 and D7".

## Context

- **PENDING D7's exit:** "the §107 golden-path test passes on the mock (with C's simulator); every CI gate is green; the §105 checklist status is recorded". Master plan §16 spells the golden path out in nine steps.
- **The CP3 golden path** (`recruitment-platform/e2e/auth/golden-path.spec.ts`) begins at the interview. The simulator seeds its own interview straight into the database, so the recruiter's half of the story (job, screening, shortlist, template, invitation) and the candidate's real sign-in were never exercised together.

## Decision

- **`backend/api/tests/test_golden_path.py`** runs the §107 flow in one test, in process against the real API. It uses the mock AI with scripted answers, the fake LiveKit and Azurite. It runs in about 12 seconds with the Python suite.
  1. **The recruiter's half:**
     - a job opened, its description read by the AI and applied;
     - three resumes uploaded and parsed;
     - screening, ranked and explained;
     - a shortlist;
     - a template with coding, strict proctoring and a required third eye;
     - an assignment and its invitation.
  2. **The candidate's half:**
     - the password set from the invitation's emailed link;
     - the desktop's DPoP sign-in with the emailed device code;
     - text answers asked for and granted;
     - the phone paired from the QR code and streaming;
     - the simulator's interview, voice and coding, with the desktop's proctoring events and recording segments.
  3. **After the interview:**
     - the evaluation;
     - the interview (13 sections), proctoring (14) and coding reports;
     - the candidate's report, approved, downloaded as a PDF from the portal;
     - the recruiter's decision;
     - the audit hash chain verified and the §97 actions present;
     - analytics;
     - a data-access request from the portal that reaches the organisation.
- **The scripted screening keys on each resume's employer, not the name**, because screening may be blind.
- **Found on the way and fixed:**
  - the §97 coverage map now names how shortlisting and decisions are actually audited (`application.shortlisted`, `application.rejected`, `hiring.decided`, beside `hiring.status_changed`);
  - rejection gained its audit assertion.
- **The §105 status** is recorded in `docs/acceptance/prd-105.md`. It covers all 30 items with their evidence, and what still needs the product owner, a third party or the Cloud Migration Plan. The same file maps the nine golden-path steps to where each is shown.

## Consequences

- A regression anywhere along the hiring story fails one fast test, not a manual run.
- **What the in-process test can't reach**, and where it is covered instead:
  - the signed installer: the desktop end-to-end suite;
  - real cameras and phones: the owner's hardware matrix;
  - spoken audio: the owner's live runs;
  - outbound webhooks: scoped out (A4).
- **D7's own exit still needs "every CI gate green".** That is the whole-build `scripts/ci-local.sh --all`, which by the owner's rule runs once at the end of the build. D7 stays open until then.
