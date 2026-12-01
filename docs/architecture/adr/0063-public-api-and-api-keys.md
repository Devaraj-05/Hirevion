# ADR-0063: The public API and organisation API keys

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D6-1 (SP-20: ATS integrations and public API)
- **Request:** the product owner, 2026-11-26: "implement d6".

## Context

- **What master plan §6.16 asks for:** a public REST API with scoped, hashed organisation API keys, rate limits and published docs. The exit criterion: API-key scope tests pass.
- **What PRD §76 asks:** enterprise integrations.
- **What exists:** the API served only signed-in people (session cookies, step-up) and the desktop app (DPoP tokens).

## Decision

- **Keys** (`api_keys`, migration 0031):
  - **Format:** `hv_<public id>_<secret>`. The public id is 12 hex digits; the secret is 256 random bits.
  - **What's kept:** only the SHA-256 of the whole key. A secret this long needs no slow hash, and checking compares hashes in constant time.
  - **Display:** the key is shown once, when created. Afterwards only its prefix identifies it.
  - **Each key has:** a name, one or more scopes, an optional expiry, its last-used time (written at most once a minute) and its revocation.
  - **At most 50 live keys** per organisation: revoked and expired keys don't count, and creations are serialised so the limit can't be raced.
- **Authentication:**
  - `Authorization: Bearer hv_…` is looked up by public id through the definer function `api_key_lookup()`, since the tenant isn't known until the key is.
  - **One answer for every failure:** an unknown, wrong, revoked or expired key, or a suspended organisation's key, all get 401 `invalid-api-key`. Nothing tells them apart.
  - A live key without the route's scope gets 403 `insufficient-scope`.
  - The data is then read in the key's own tenant (row-level security).
- **Scopes:** `jobs:read`, `candidates:read`, `interviews:read`, `results:read`.
- **The calls** are read-only (`/api/v1/public/…`): jobs, a job's applications with their candidates, interviews, and an interview's result. The result is the interview's own evaluation (never a calibration re-run) with the people's score changes laid over it, exactly as the portal and reports show it.
  - Writing (creating candidates from an ATS) comes with the sync engine (D6-2), where external ids map records idempotently.
- **Rate limit:** 600 requests a minute per key, with the `RateLimit` headers on every answer, errors included, as for other routes (ADR-0010).
- **Administration → API keys** (`admin.api_keys.manage`):
  - list, create (needs a confirmed password, step-up) and revoke;
  - creating and revoking are audited (`api_key.created`, `api_key.revoked`).
- **Published docs:** `docs/api/public-api.md`, plus the OpenAPI document's `public` tag.

## Consequences

- An organisation can connect its own systems without sharing a person's account.
- A leaked key is limited to its scopes and its organisation, and can be revoked at once. Its prefix in the list shows which one it was.
- Keys are not tied to IP addresses. An allow-list per key can come later if organisations ask.
