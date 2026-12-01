# ADR-0064: ATS integrations

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D6-2 (SP-20: ATS integrations and public API)
- **Request:** the product owner, 2026-11-26 and 2026-12-01: "implement d6".

## Context

- **What master plan §6.16 asks for:**
  - one provider-neutral adapter interface covering jobs, candidates, applications, status and results;
  - an idempotent sync with external-id mapping;
  - no provider logic in the core services, enforced by a lint rule;
  - adapters for custom REST and for six vendors, with contract tests against local mocks.
- **What PRD §76 asks:** "do not hard-code provider-specific logic into core recruitment services".
- **This part** builds the interface, the sync, the custom REST adapter, the rule and the page. The six vendors are D6-3.

## Decision

- **The interface** (`hirevion_core.integrations.model`):
  - `AtsAdapter` with `jobs()`, `candidates(job)`, `push_result(result)` and `aclose()`, over neutral records: `ExternalJob`, `ExternalCandidate` (with its application) and `OutboundResult`.
  - An `AdapterError` carries a message that is safe to show and store. It names the call and the status, never a body or a secret.
- **The providers** live in `integrations/adapters/` and nowhere else, behind a registry: provider → validator, factory and the names of its secret fields.
- **The lint rule** is `tests/test_adapter_boundary.py`. It fails if a provider's name or API host appears in backend source outside the adapters.
- **The custom REST adapter:** any JSON REST ATS, described by configuration rather than code:
  - the base URL;
  - the auth (a bearer token or a named header);
  - per part, the path and RFC 6901 pointers into its answers;
  - for results, the method, the path and the names the neutral fields are sent under.
  - External ids are escaped into paths.
- **Network safety (SSRF):** the base URL is typed by the organisation, so the server must not become a way into its own network.
  - HTTPS only, with no credentials, query or fragment in the URL.
  - Every address the host resolves to must be public: loopback, private, link-local (cloud metadata) and reserved ranges are refused.
  - Redirects are not followed; there are 5 s and 20 s timeouts; answers are capped at 5 MiB.
  - **Every connection is checked when it is made:** the transport's network backend resolves the host itself, refuses it unless every address is global (IPv4-mapped addresses unwrapped), and connects to the checked address. A name that answers publicly first and privately later (DNS rebinding) still can't reach inside.
  - `HV_INTEGRATIONS_ALLOW_PRIVATE` relaxes these checks for local mocks only.
- **Credentials** are sealed with AES-256-GCM under `HV_INTEGRATIONS_KEY` (32 random bytes, base64):
  - the integration's id is the associated data, so a sealed value can't be moved to another integration;
  - they are never returned or audited;
  - without the key, connecting is refused with 503 `integrations-key-missing`. Credentials that can't be read (the key changed) end the sync as a recorded failed run that asks for them again;
  - **they never follow the integration to another address:** changing its base URL or sign-in requires entering them again.
  - **Libraries:** `cryptography` and `httpx` are used from the lockfile, where `pyjwt[crypto]` and `openai` already bring them.
- **The sync** (`integrations/sync.py`), one at a time per integration (its row is locked):
  - **Idempotent:** every external record is found again through `integration_links` (integration, kind, external id → local id) before anything is created.
  - **Jobs** are created as drafts that a recruiter completes. A job already closed in the ATS isn't imported. Later syncs keep the title, and the location and description when the ATS sends them, in step. Hirevion's own status is left alone.
  - **Each record runs in a savepoint:** one the database or a rule refuses (an id over 200 characters, a field out of range) is skipped and counted, without undoing the others.
  - **Candidates** are matched by link, then by email or phone (the same rule as resumes), else created.
  - **Applications** are created with `source = 'ats'` at the `uploaded` stage, which screening skips until a resume arrives.
  - **Results:** for each linked application whose interview has a newer ready evaluation, the scores as the portal shows them (people's changes included) and the hiring status are pushed, once per evaluation.
  - **Recording:** every run is recorded in `integration_runs` with its counts. An ATS failure is stored on the run and the integration instead of being raised, and each run is audited (`integration.synced`).
- **Administration → Integrations** (`admin.integrations.manage`):
  - connect, switch on and off, and remove, all with step-up and all audited;
  - sync now, with the last run's counts and error.
  - Removing an integration keeps the jobs and candidates it brought.

## Consequences

- An organisation on any JSON REST ATS can connect today without code. D6-3's vendors use the same interface and boundary.
- **Syncs run in the request**, holding the integration's row while they call the ATS. A scheduled sync, and a sync triggered when an evaluation is ready, belong with the worker (a later part).
- **A push is an outside effect inside the transaction.** If the request failed after a push, the next sync would send that result again. ATS endpoints should treat a repeated evaluation id as the same result.
- Outbound webhooks stay out of scope (product owner, 2026-10-25).
