# D4-5: passkeys and the SSO-only mode

The last part of D4, SP-19 enterprise identity (MASTER §6.15, §8 "MFA … and passkeys", §14 SP-19). It follows TOTP (ADR-0086), OIDC (ADR-0087), SAML (ADR-0100) and SCIM (ADR-0101). Its ADR is ADR-0102.

**Goal:**

- **Passkeys:** recruiters, admins and the rest of the recruiter side can register passkeys (WebAuthn), sign in with one without a password, and confirm sensitive changes with one.
- **The SSO-only mode:** an organisation can require its people to sign in through its identity provider.

**Exit:**

- In Chromium (a virtual authenticator), a passkey is registered on Account, signs in, and confirms a step-up.
- In SSO-only mode, a member's password, passkey and reset are refused, while an organisation admin keeps them as the way back in.

## Decisions

### Passkeys

- **Verification:** WebAuthn Level 3 ceremonies, verified by `webauthn` (py_webauthn 3, BSD-3-Clause, Duo Labs: CBOR, COSE, signatures and the counter), never by our own parsing. It is the one new dependency. Its own dependencies are cbor2 (MIT), pyasn1 and pyasn1-modules (BSD) and pyOpenSSL (Apache-2.0).
- **The relying party:**
  - its ID is `HV_WEBAUTHN_RP_ID`, by default the host of `HV_WEB_ORIGIN`;
  - its name is "Hirevion";
  - the origins accepted are the recruiter app's own (the CSRF allow-list, `HV_ALLOWED_ORIGINS`).
- **Registration:**
  - only from Account, signed in and stepped up;
  - discoverable credentials (a resident key is required), user verification required, attestation `none`;
  - ES256, EdDSA and RS256;
  - the user's existing passkeys are excluded;
  - at most 10 per account, each with a name.
- **Storage:** `passkeys` (migration 0044, row-level security) keeps the credential ID (unique), public key, counter, transports, AAGUID, whether it is backed up, its name and when it was last used.
- **Ceremonies:**
  - the challenge (32 random bytes) is kept in Valkey for 5 minutes under a random ceremony id, and taken with GETDEL, so it is single-use;
  - registration and step-up ceremonies are bound to the session that started them.
- **Sign-in without a username:**
  - `POST /auth/passkeys/login/options`, then `navigator.credentials.get()`, then `POST /auth/passkeys/login`;
  - the credential is looked up across organisations by a SECURITY DEFINER function `auth_passkey_lookup(bytea)`, the same way API keys are;
  - user verification is required, so a passkey counts as two factors and Hirevion's TOTP isn't asked;
  - a counter that goes backwards is refused (a cloned authenticator) and audited;
  - disabled accounts and suspended organisations are refused;
  - it is audited as `auth.login.succeeded` with `method: passkey`.
- **Step-up with a passkey:** `POST /auth/step-up/passkey/options`, then `POST /auth/step-up/passkey`. Only the session user's own passkeys are allowed.
- **Managing them:**
  - `GET /auth/passkeys`, `PATCH /auth/passkeys/{id}` (rename) and `DELETE /auth/passkeys/{id}` (step-up);
  - audited as `auth.passkey.added`, `.renamed` and `.removed`.
- **`GET /auth/session`:** its `sign_in` gains `passkey`, so the web offers what the user has.

### The SSO-only mode

- **The setting:** `organization_settings.security.sso_only`, through `PUT /organization/security` (step-up, audited before and after).
  - Turning it on needs an enabled SSO connection (409 `sso-not-configured`).
  - The Platform organisation can't turn it on.
- **Who it covers:** members who don't hold the organisation's admin role.
- **What it refuses for them** (403 `sso-required`):
  - password sign-in, after the password checks out, so a wrong password still reveals nothing;
  - passkey sign-in;
  - password and passkey step-up;
  - registering a passkey;
  - setting a password, and the reset email (which isn't sent; the answer stays the same).
- **What it leaves open:**
  - organisation admins keep their password (with TOTP) and their passkeys, so a broken identity provider can't lock the organisation out (break-glass);
  - SSO, and step-up through SSO.
- **What the web shows:** `sign_in` reports what is allowed, and the sign-in page says "Your organisation signs in with single sign-on" and offers the SSO button.

### Web

- **Sign-in page:** "Sign in with a passkey", wherever the browser supports WebAuthn.
- **Account:** a Passkeys card: add (named; step-up), list (name, added, last used, synced or not), rename and remove.
- **Step-up dialog:** "Use a passkey" when the user has one.
- **WebAuthn helpers** (`src/auth/webauthn.ts`) turn the server's JSON options into the browser's types and back, with no new dependency.
- **Both locales.** The e2e spec `e2e/auth/passkeys.spec.ts` uses Chromium's virtual authenticator (CDP `WebAuthn` domain) against the real API.

## Steps (TDD: each test written failing first)

1. **Core:**
   - `identity/fake_authenticator.py`: a software authenticator with a P-256 key that makes `none` attestations and signed assertions, for the tests;
   - `identity/passkeys.py`, with unit and DB tests for every rule above (wrong origin, RP ID, challenge or ceremony, replay, counter, UV off, another user's passkey, limits, exclusions).
2. **Migration 0044:** `passkeys` and `auth_passkey_lookup`. The model follows; up and down are tested.
3. **The SSO-only mode** in `security.py` and `AuthService` (login, step-up, reset, set password) and the passkey paths. DB tests.
4. **API:**
   - the passkey routes, rate-limited per IP or per session;
   - `organization_security` gains `sso_only`, and the session gains `sign_in.passkey`;
   - the authorization matrix;
   - API tests.
5. **OpenAPI** and the client regenerated.
6. **Web:**
   - helpers, the sign-in button, the step-up option and the Passkeys card, in both locales;
   - vitest, typecheck and biome;
   - the e2e spec, run once against the live stack.
7. **Docs:** ADR-0102, the runbook, `.env.example`, STATUS, and PENDING D4-5. D4 is then complete.
