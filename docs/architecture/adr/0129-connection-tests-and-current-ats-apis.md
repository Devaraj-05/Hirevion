# ADR-0129: Connection tests, and the ATS adapters brought to today's APIs

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 103
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".
- **Changes:** the Greenhouse, Oracle and Workday parts of [ADR-0065](0065-vendor-ats-adapters.md).

## Context

- **The audit** asks for a connection test for every ATS. Until now the only way to see whether a connection worked was a full sync.
- **Reading each provider's current documentation for the test** showed that three of the six vendor adapters could not have worked:
  - **Greenhouse** removed Harvest v1 and v2 on 31 August 2026. v3 has other sign-in, paging and resources.
  - **Oracle's** `recruitingICEJobRequisitions` is the career site's own search. Requisitions are `recruitingJobRequisitions`, and applications name a person's id but not their email.
  - **Workday's** REST directory has no `jobRequisitions` and no `jobApplications` in its recruiting service.
- **Lever, SAP SuccessFactors and iCIMS** still work as described. SAP deletes Basic sign-in for its APIs on 12 November 2027 (Knowledge Base article 3796078). iCIMS calls Basic its legacy sign-in and describes the newer one to partners only.

## Decision

### The test

- **`POST /organization/integrations/{id}/test`** (`admin.integrations.manage`, audited as `integration.tested`) signs in with the stored credentials and reads one record of each part: jobs, applications, candidates. It writes nothing here or at the ATS, and works for a connection that is switched off.
- **Each adapter lists its own smallest reads** (`probes()`), so no provider's name leaves the adapters.
- **Every part gets one plain outcome:** works; works, but empty; not set up; sign-in refused; not allowed; not found; wrong address; no answer; the ATS has a problem; the ATS is busy; settings incomplete; unexpected answer. The page says what to do about each. The call and its status are shown below it, never a body, a query or a credential.
- **A missing permission doesn't end the test,** so all of them are named at once. A refused sign-in, a wrong address or no answer does.
- **What the real services do differs from their pages,** so:
  - a 400 from a token endpoint is a refused sign-in (RFC 6749 allows it; Greenhouse does it);
  - a 403 for every part is a refused key, not a missing permission (Lever does it).
- **It doesn't wait:** a busy ATS isn't tried again, and the whole test ends after 40 seconds. No database transaction is held meanwhile.
- **The page tests a connection by itself** after it is made or changed.
- **Sending results back isn't tested,** because that would mean sending one. The page says so.

### The adapters

- **Greenhouse (Harvest v3):**
  - OAuth client credentials at `https://auth.greenhouse.io/token`. `on_behalf_of` is the user to act as.
  - Pages follow the `Link` header, which must stay on the configured API.
  - Templates, drafts and confidential jobs aren't imported, nor are private candidates.
  - **Whoever opted out of AI-assisted review of their application isn't imported.** If Hirevion may not read who did, the sync stops with that reason instead of bringing them in.
  - Results are an admin-only note on the application.
- **Oracle:** `recruitingJobRequisitions` (one still being written or approved isn't a job yet), `recruitingJobApplications` without disqualified, rejected or withdrawn ones, and each remaining person from `recruitingCandidates`. Only renamed fields are stored, so a corrected default reaches everyone.
- **Workday:**
  - Jobs are `jobPostings`; one past its end date is closed.
  - A job's applicants come through Workday's query language, with a query the organisation gives (`candidates_query`), because sources and fields differ per tenant. Only an id of plain characters goes into it. Without a query, only jobs come in.
- **An HTML description** arrives as plain text.
- **The address of a token endpoint** counts as part of where credentials go: changing it needs them again.

## Consequences

- **A Greenhouse connection made before this** needs the new client ID and secret. Its stored v1 address is read as v3.
- **Checked against the real services** with credentials that don't exist (Greenhouse, Lever: a refused sign-in, correctly named). Reading real data still needs an account at each vendor. The contract tests' stand-ins follow the cited pages.
- **Before 12 November 2027** the SAP adapter needs OAuth (a signed SAML assertion or OIDC).
