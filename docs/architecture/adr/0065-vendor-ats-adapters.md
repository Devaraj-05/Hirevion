# ADR-0065: Vendor ATS adapters

- **Status:** Accepted (Greenhouse and Lever, D6-3a; the other four follow in D6-3b and D6-3c)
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
  - **Jobs:** `per_page`/`page` paging; drafts are skipped; status maps to open or closed; the first office is the location.
  - **Candidates:** each application's candidate (`GET /candidates/{id}`).
  - **Results:** written as an admin-only note through `POST /candidates/{id}/activity_feed/notes` with the `On-Behalf-Of` header, only when the organisation names the Greenhouse user to write as.
- **Lever** (Data API v1, `https://api.lever.co/v1`):
  - **Auth:** HTTP Basic with the API key.
  - **Jobs:** published postings, following `{data, hasNext, next}` offsets.
  - **Candidates:** opportunities, with the application id when there is one.
  - **Results:** a note through `POST /opportunities/{id}/notes?perform_as=`, only when the organisation names the Lever user.
- **Where results go:** Greenhouse and Lever have no general score fields, so results are written as notes. A score field in an ATS's own schema needs that ATS's custom-field setup, so it isn't assumed.
- **Contract tests** (`tests/integrations/test_vendor_contracts.py`) run each adapter against a local mock shaped like the vendor's documented answers. They check:
  - the host, the paging parameters, the auth header and the write-back request;
  - how missing or partial records are read.
- **Administration → Integrations** offers each vendor by name: its API key, an optional base URL and the user to write results as.

## Consequences

- An organisation on Greenhouse or Lever connects with an API key. Field mapping is needed only for other ATSs (the custom REST adapter).
- **Live certification is pending** until each vendor's sandbox credentials are available. The mocks follow the documented shapes, not a recorded live exchange.
- **Greenhouse's Harvest v1** may be retired in favour of a newer version; if that happens, a new module changes nothing outside the adapters.
