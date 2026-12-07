# ADR-0087: Single sign-on with OpenID Connect (Entra ID and any OIDC provider)

- **Status:** Accepted (D4-2)
- **Date:** 2026-12-07
- **Sub-project:** D4 SP-19, enterprise identity. Its second part, after TOTP (ADR-0086); SAML (D4-3), SCIM (D4-4), and passkeys with the SSO-only mode (D4-5) follow.
- **Request:** MASTER §6.15 and §14 SP-19: per-organisation SSO (Entra ID and generic OIDC), home-realm discovery by verified domain, just-in-time provisioning with role mapping, tested against Keycloak locally.
- **Plan:** `docs/superpowers/plans/2026-12-07-d4-2-oidc-sso.md`.

## Context

- **Sign-in today:** email and password, then TOTP for admins (ADR-0086), giving a server session (ADR-0013). Sensitive changes ask for the password again (step-up, ADR-0014).
- **What enterprises need:** their people sign in with the organisation's own identity provider, so joiners and leavers, passwords and MFA stay in one place.
- **No admin settings pages:** the owner removed them (ADR-0079); the admin web app manages recruiters only. So SSO is configured through the API, as the two-step policy is.

## Decision

### The provider connection

- **One connection per organisation** (`sso_connections`, a tenant table under row-level security). Its `protocol` is `oidc`; D4-3 adds `saml`.
- **Providers:**
  - `entra`: the issuer is pinned to the organisation's tenant GUID (`https://login.microsoftonline.com/{tenant}/v2.0`), and the ID token's `tid` must match. `common`, `organizations` and `consumers` are refused, which closes the cross-tenant ("nOAuth") hole.
  - `oidc`: any issuer. The ID token must say `email_verified: true`.
- **Saving** reads the provider's discovery document first; an unusable one answers 422 `sso-provider-unusable`.
- **The client secret** is sealed with AES-256-GCM under `HV_SSO_KEY` (32 random bytes, base64; `hv env-sync` generates it). The associated data is the connection id plus the purpose. It is never returned, logged or audited. Without the key, set-up answers 503 `sso-key-missing`.
- **Routes:** `GET /organization/sso`, `PUT` and `DELETE /organization/sso/connection`. They need `admin.security.manage`, and changes need a step-up. Audited as `sso.connection.saved` and `.deleted`.

### Our own OIDC client

- **No new auth library:** the existing `pyjwt[crypto]` and `httpx`.
- **The flow:** the authorization code flow with PKCE (S256), `state` and `nonce`. The code is exchanged with `client_secret_post`.
- **ID-token checks** (OIDC Core 3.1.3.7):
  - asymmetric algorithms only, so `alg: none` and the HS256 key-confusion attack fail;
  - the key by `kid` from the JWKS, fetched again once for an unknown `kid`, at most once a minute;
  - `iss`, `aud`, `azp` when present, `exp` and `iat` with 60 s leeway, `nonce`;
  - `auth_time` for a step-up.
- **Fetches** go through the integrations' SSRF-safe transport (ADR-0064): https only, public addresses only, no redirects, 1 MiB cap. `HV_SSO_ALLOW_PRIVATE` lifts this for the local Keycloak only; it stays false anywhere real.

### Verified domains

- **Claiming:** the admin adds a domain (`POST /organization/sso/domains`) and publishes a TXT record `hirevion-verification=<token>` at `_hirevion.<domain>`.
- **Verifying:** `POST /organization/sso/domains/{id}/verify` looks the record up with `dnspython`, the one new dependency (pure Python, ISC licence).
- **One owner:** a domain is verified by one organisation at most (a partial unique index); a second answers 409 `domain-taken`.
- **Audited** as `sso.domain.claimed`, `.verified` and `.removed`.

### Signing in

- **Home-realm discovery:** "Use single sign-on" on the sign-in page sends the typed email to `POST /auth/sso/start`.
  - A SECURITY DEFINER function, `auth_sso_for_domain`, finds the active organisation that verified the domain and has an enabled connection. Otherwise the answer is 404 `sso-not-configured`.
  - That a domain uses SSO is revealed; that an account exists is not. The route is rate-limited per IP.
- **Flow state** lives in Valkey for 10 minutes (`HV_SSO_FLOW_MINUTES`). It is keyed by the SHA-256 of `state` and taken with GETDEL, so it is single-use.
- **Bound to the browser:** a `__Host-hv_sso` cookie, whose hash the state keeps, ties the flow to the browser that started it, so no login CSRF. The callback is a top-level GET, so the Lax cookie arrives.
- **The callback** (`GET /auth/sso/callback`):
  - its `redirect_uri` comes from the request's `Origin` when that is `HV_WEB_ORIGIN` or listed in `HV_SSO_EXTRA_ORIGINS`;
  - where it sends the user next is a checked relative path, never an open redirect;
  - a refusal goes back to `/login?sso=<reason>`, with the reasons `failed`, `expired`, `cancelled`, `no-account`, `disabled` and `domain`. It is audited as `auth.sso.failed`.
- **Matching an account:**
  1. by the link (connection, `sub`) in `sso_identities`;
  2. otherwise by email, but only in a domain this organisation verified and only for this organisation's own account. That account is then linked. A second subject can't take over a linked account.
  - Invited accounts are activated.
  - Disabled accounts and suspended organisations are refused.
- **Just-in-time provisioning** (on by default; it can be turned off):
  - the name from `name`, else `given_name` with `family_name`, else the email's local part;
  - roles from the claim the connection names (for example `groups`), mapped value by value to this organisation's roles; with no match, the connection's default role, else Recruiter;
  - the access scope is the roles' default (`own` for recruiters);
  - roles apply at creation only; later changes are made in Hirevion, or through SCIM (D4-4);
  - a mapping can't grant permissions the configuring admin lacks (the invitation escalation guard);
  - audited as `user.provisioned`.
- **Two-step sign-in:** an SSO sign-in doesn't ask for Hirevion's TOTP code; the organisation's provider owns MFA for its users. ADR-0086 still applies to password sign-ins. The sign-in is audited as `auth.login.succeeded` with `method: sso`.

### Step-up for SSO users

- **The dialog** offers "Confirm with single sign-on" (`POST /auth/sso/step-up`). It sends the user to the provider again with `prompt=login` and `max_age=0`.
- **The callback needs** a fresh `auth_time`, the same linked user and the same session. It then marks the session stepped up (audited `auth.step_up.succeeded`, `method: sso`) and returns to the page, where the user makes the change again.
- **Users without a password** (provisioned just in time) see only that option. `GET /auth/session` says which methods the user has (`sign_in: {password, sso}`), and Account explains that the organisation's sign-in manages their password and email.

### Local development

- **Keycloak** runs under the compose profile `sso` (`hv up --sso`, port 8180, digest-pinned, no stored data). It imports a synthetic `hirevion-dev` realm with two users in two groups and a confidential PKCE client. The users have fixed ids, so their subjects stay the same when the container is recreated; a linked account refuses a new subject, as it should.
- **Its redirect URIs** are the Caddy origin (`https://app.hirevion.localhost`) and the sign-in e2e suite's (`http://app.hirevion.localhost:3100`, which `HV_SSO_EXTRA_ORIGINS` must list).
- **`hv sso-dev`** connects the seeded Acme organisation to it: `hirevion-admins` maps to org_admin, the default role is recruiter, and the realm's `.example.test` domain is marked verified (no DNS). It refuses production.
- **Tests:**
  - an in-process fake provider (`identity/fake_idp.py`, an RSA key behind `httpx.MockTransport`) drives the core and API tests;
  - the gated Playwright spec `e2e/auth/sso.spec.ts` (`HV_E2E_SSO=1`) signs in through Keycloak's own page.

## Consequences

- **The owner's stack** needs `uv run hv env-sync` (for `HV_SSO_KEY`) and `uv run hv migrate` (0036), once. To try SSO locally: `hv up --sso`, `hv sso-dev`, and `HV_SSO_ALLOW_PRIVATE=true` for `hv api`.
- **Losing `HV_SSO_KEY`** makes the stored client secrets unreadable (503 `sso-secret-unreadable`); the admin enters the secret again. Rotating the key isn't built.
- **The live Entra ID test** needs a real tenant and an app registration. It is an owner hands-on item.
- **Not here:**
  - a web page for the configuration (the owner's choice, ADR-0079);
  - SAML (D4-3), SCIM deprovisioning (D4-4), and enforcing SSO-only sign-in (D4-5);
  - single logout at the provider; signing out ends the Hirevion session only;
  - role changes from the provider after provisioning (SCIM, D4-4).
