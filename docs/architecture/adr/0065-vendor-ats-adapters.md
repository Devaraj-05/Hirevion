# ADR-0065: Vendor ATS adapters

- **Status:** Accepted (Greenhouse and Lever, D6-3a; SuccessFactors and Oracle, D6-3b; Workday and iCIMS, D6-3c). The Greenhouse, Oracle and Workday parts are replaced by [ADR-0129](0129-connection-tests-and-current-ats-apis.md).
- **Date:** 2026-12-01
- **Sub-project:** D6-3 (SP-20: ATS integrations and public API)
- **Request:** the product owner, 2026-12-01: "continue with D6-2 then D6-3 and D7".

## Context

- **What master plan §6.16 asks for:** adapters for Greenhouse, Lever, Workday, SAP SuccessFactors, Oracle Recruiting and iCIMS. Each is "built against the vendor's documented API, with contract tests against local mocks. Live certification needs each vendor's sandbox credentials."
- **What ADR-0064 provides:** the interface, the sync, the SSRF-safe HTTP client, sealed credentials and the provider boundary rule.

## Decision

- **One module per vendor** in `integrations/adapters/`, registered with its validator and its secret fields. Shared helpers live in `adapters/common.py`:
  - Basic auth, escaped path segments, query strings, names and first values;
  - a plain-text note of a result;
  - a 200-page stop on any listing, so a runaway paginator fails loudly.
- **Greenhouse** (Harvest API v1, `https://harvest.greenhouse.io/v1`):
  - **Auth:** HTTP Basic with the API key and an empty password.
  - **Jobs:** `per_page`/`page` paging; drafts are skipped; status maps to open or closed; the first office is the location. A job's notes are private to the hiring team, so they aren't imported.
  - **Candidates:** one paged listing (`GET /candidates?job_id=`), not a request per candidate. Only an active application to the job is imported, never a rejected one or a prospect.
  - **Results:** written as an admin-only note through `POST /candidates/{id}/activity_feed/notes` with the `On-Behalf-Of` header, only when the organisation names the Greenhouse user to write as.
- **Lever** (Data API v1, `https://api.lever.co/v1`):
  - **Auth:** HTTP Basic with the API key.
  - **Jobs:** published postings, following `{data, hasNext, next}` offsets.
  - **Candidates:** opportunities that aren't archived. The person is the opportunity's `contact`, so one person applying to two postings is one candidate; each opportunity is one application.
  - **Results:** a note on the opportunity through `POST /opportunities/{id}/notes?perform_as=`, only when the organisation names the Lever user.
- **SAP SuccessFactors** (Recruiting OData v2, the data centre's API server):
  - **Auth:** HTTP Basic with `user@companyId` and the password.
  - **Paging:** `$format=json`, server-driven, following `d.__next`; no `$top`, which would cap the whole answer in OData v2. A next link must match the API's scheme, host and effective port and stay under its path.
  - **Jobs:** `JobRequisition`, with `jobReqLocale` expanded for the title (`externalTitle`, else `jobTitle`, renameable). A `closedDateTime` marks it closed.
  - **Candidates:** `JobApplication` filtered by requisition id, plus the organisation's own status clause (`application_filter`, plain OData only), since statuses are configured per company.
  - **Results:** when `write_back` is on, a `JobApplicationComments` entry.
- **Oracle Recruiting** (Fusion Cloud HCM REST, resources 11.13.18.05):
  - **Auth:** HTTP Basic with an integration user.
  - **Paging:** `onlyData`, `limit` and `offset`, while `hasMore`.
  - **Jobs:** `recruitingICEJobRequisitions`. A closed, filled or cancelled status (renameable field and values) marks a requisition closed, so it isn't imported.
  - **Candidates:** `recruitingJobApplications?q=RequisitionId=`. A non-numeric id is quoted into the filter.
  - **Renaming:** tenants rename and extend these, so every resource and field name can be renamed (letters, digits and `_` only).
  - **Results:** not written back until a write endpoint is certified.
- **Workday** (REST API, `https://{host}/ccx/api/recruiting/v4/{tenant}`):
  - **Auth:** an API client's refresh token is exchanged at `/ccx/oauth2/{tenant}/token` (HTTP Basic with the client id and secret) for a bearer token. If the token is refused partway through (a long run outlives it), it is renewed once.
  - **Collections:** `{total, data}`, paged with `limit` and `offset`.
  - **Jobs and candidates:** requisitions (title, primary location; a status mentioning closed, filled, frozen or cancelled marks it closed) and their applications with the candidate. The application filter's name can't be a paging parameter.
  - **Renaming:** the resource names depend on the tenant's REST directory, so they can be renamed (letters, digits and `_`).
  - **Results:** not written back until certified.
- **iCIMS** (`https://api.icims.com/customers/{customerId}`):
  - **Auth:** HTTP Basic with an integration user.
  - **Search API:** `POST /search/{profile}` with filters, at most 1,000 ids per call. Each next page asks for ids greater than the last, keeps only new ids, stops when nothing new arrives, and stops at 20,000.
  - **Settings:** the host and the customer id are kept apart, and the customer path is added per request, so checking the stored settings again at each sync changes nothing.
  - **Jobs:** each read with `fields=jobtitle,joblocation,folder`; a "Closed" folder means closed.
  - **Candidates:** applicant workflows filtered by job, then each workflow's person. Rejected, withdrawn and declined workflows are skipped (renameable). iCIMS has no bulk read, so they are read one by one, with 429s retried.
  - **Results:** not written back until certified.
- **A result an adapter didn't write** (no user named yet) isn't marked as pushed, so it goes out once a user is named.
- **Rate limits:** an ATS answering 429 is retried after its `Retry-After` (at most 10 s, three times).
- **Settings are checked when saved:** the base URL's shape, Greenhouse's numeric user id, and renamed field names (letters, digits and `_`). Ids are checked as ASCII digits wherever they become numbers.
- **Base URLs in the page** must be `https://`. The API also accepts `http://` for tenant hosts, so local mocks can be connected through the API directly.
- **Where results go:** Greenhouse and Lever have no general score fields, so results are written as notes. A score field in an ATS's own schema needs that ATS's custom-field setup, so it isn't assumed.
- **Contract tests** (`tests/integrations/test_vendor_contracts.py`) run each adapter against a local mock shaped like the vendor's documented answers. They check:
  - the host, the paging parameters, the auth header and the write-back request;
  - how missing or partial records are read.
- **Administration → Integrations** offers each vendor by name: its API key, an optional base URL and the user to write results as.

## Consequences

- An organisation on Greenhouse or Lever connects with an API key. Field mapping is needed only for other ATSs (the custom REST adapter).
- **Live certification is pending** until each vendor's sandbox credentials are available. The mocks follow the documented shapes, not a recorded live exchange.
- **Greenhouse's Harvest v1** may be retired in favour of a newer version; if that happens, a new module changes nothing outside the adapters.
