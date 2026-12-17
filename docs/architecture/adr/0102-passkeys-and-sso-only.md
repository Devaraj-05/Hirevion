# ADR-0102: Passkeys (WebAuthn) and the SSO-only mode

- **Status:** Accepted (D4-5)
- **Date:** 2026-12-18
- **Sub-project:** D4 SP-19, enterprise identity. Its fifth and last part, after TOTP (ADR-0086), OpenID Connect (ADR-0087), SAML (ADR-0100) and SCIM (ADR-0101).
- **Request:** MASTER §6.15 ("SCIM 2.0, passkeys (WebAuthn), and an SSO-only mode"), §8 ("MFA: TOTP … recovery codes and passkeys") and §14 SP-19.
- **Plan:** `docs/superpowers/plans/2026-12-18-d4-5-passkeys-sso-only.md`.

## Context

- **What recruiters have today:** a password with TOTP (ADR-0086), or their organisation's single sign-on (ADR-0087, ADR-0100).
- **Why passkeys:** they are phishing-resistant (bound to our relying party), need nothing typed, and count as two factors when the device verifies the user.
- **Why an SSO-only mode:** enterprises that run SSO want their identity provider to be the only door, so leaving the company or losing MFA there ends access everywhere. SCIM (ADR-0101) already disables accounts; SSO-only closes the local doors too.
- **The risk an SSO-only mode brings:** a broken provider must not lock the organisation out.

## Decision

### Passkeys

- **Verification:** WebAuthn ceremonies are verified by `webauthn` (py_webauthn 3, BSD-3-Clause, maintained by Duo Labs): CBOR, COSE keys, signatures, flags and the counter. We never parse CBOR or COSE ourselves.
  - It is the one new dependency. It brings cbor2 (MIT), pyasn1 and pyasn1-modules (BSD) and pyOpenSSL (Apache-2.0).
  - The web side needs none: `src/auth/webauthn.ts` converts the JSON options and credentials (base64url).
- **The relying party:**
  - its ID is `HV_WEBAUTHN_RP_ID`, by default the host of `HV_WEB_ORIGIN` (`app.hirevion.localhost` locally). Changing it makes every registered passkey useless;
  - its name is "Hirevion";
  - the origins accepted are the recruiter app's own: the CSRF allow-list `HV_ALLOWED_ORIGINS`, so the sign-in e2e origin works too.
- **Registration**, on Account only, signed in and stepped up:
  - discoverable credentials (resident key required), so sign-in needs no username;
  - user verification required;
  - `none` attestation: we don't vet authenticator models;
  - ES256, EdDSA and RS256;
  - the account's own passkeys are excluded, so one device holds one;
  - at most 10 per account, each named (1–80 characters).
- **Storage** (`passkeys`, migration 0044, row-level security):
  - the credential ID, unique on the platform;
  - the public key, the counter, transports and AAGUID;
  - whether it is synced (backed up), its name, and when it was added and last used.
- **Ceremonies:**
  - the challenge (32 random bytes) waits in Valkey for 5 minutes under a random ceremony id (the key is its SHA-256);
  - it is taken once with GETDEL;
  - registration and step-up ceremonies are bound to the session that started them; a ceremony of another kind is refused.
- **Sign-in without a username** (`POST /auth/passkeys/login/options`, then `navigator.credentials.get()`, then `POST /auth/passkeys/login`):
  - the credential is found across organisations by the SECURITY DEFINER function `auth_passkey_lookup(bytea)`, as API keys are;
  - the user handle must be the account's;
  - user verification is required, so the passkey is two factors and Hirevion's TOTP isn't asked, as with SSO;
  - a counter that doesn't move forward (a copied authenticator) is refused and audited as `auth.login.failed` (`reason: counter`). Synced passkeys that keep their counter at 0 work;
  - disabled accounts and suspended organisations are refused only after the passkey verified, so a stranger learns nothing. An unknown, unverified, disabled or suspended one all answer 401 `passkey-invalid`; a stale ceremony is 400 `passkey-ceremony-expired`;
  - it is audited as `auth.login.succeeded` with `method: passkey`.
- **Step-up** (`POST /auth/step-up/passkey/options`, then `POST /auth/step-up/passkey`) accepts only the session user's own passkeys. It marks the session stepped up, as the password does (ADR-0014).
- **Managing them** (Account):
  - `GET /auth/passkeys`, `PATCH /auth/passkeys/{id}` (rename) and `DELETE /auth/passkeys/{id}` (step-up);
  - audited as `auth.passkey.added`, `.renamed` and `.removed`.
- **`GET /auth/session`:** its `sign_in` gains `passkey` (the user has one that works) and `sso_only`.
- **Rate limits:**
  - sign-in shares the sign-in limit per IP;
  - registration and step-up have their own limit per IP.

### The SSO-only mode

- **The setting:** `organization_settings.security.sso_only`, through `PUT /organization/security` (`admin.security.manage`, step-up, audited with before and after).
  - Left out of a PUT, it doesn't change.
  - Turning it on needs an enabled SSO connection (409 `sso-not-configured`).
  - The Platform organisation can't turn it on.
- **Who it covers:** the organisation's members, except holders of its admin role. Admins keep their password (with TOTP) and their passkeys as the way back in when the provider fails (break-glass). The last-admin rule (ADR-0014) means there is always one.
- **What it refuses for members** (403 `sso-required`):
  - password sign-in, checked only after the password is right, so a wrong password still reveals nothing;
  - passkey sign-in, after the passkey verified;
  - password and passkey step-up;
  - registering a passkey;
  - setting a password from an invitation or reset link.

  A member's reset request sends no email and gets the same answer as everyone else.
- **What it leaves:**
  - single sign-on and step-up through it;
  - existing sessions, which run out as usual.
- **`sign_in`** reports `password` and `passkey` as off for members, and `sso_only` as on.
- **The web:**
  - the sign-in page answers a member's password with "Your organisation signs you in with single sign-on";
  - the step-up dialog offers SSO;
  - Account hides the Passkeys card.
- **A disabled or deleted SSO connection** leaves members without a way in until an admin connects it again or turns the mode off. That is the point of the mode.

### Web

- **Sign-in page:** "Sign in with a passkey", shown once the browser proves it has WebAuthn. A closed prompt, an unknown passkey and the SSO-only mode each have their own message.
- **Account:** a Passkeys card. It lists each passkey's name, when it was added and last used, and whether it is synced. It can add one (named; the step-up comes first), rename one, and remove one (confirmed; step-up).
- **Step-up dialog:** "Confirm with a passkey" when the user has one. A user without a password who has a passkey sees only the passkey and SSO.
- **Text** is in both locales.
- **The e2e spec** `e2e/auth/passkeys.spec.ts` uses Chromium's virtual authenticator (the DevTools protocol's WebAuthn domain). A fresh super admin adds a passkey on Account, signs in with it alone, and removes it with a passkey step-up.

## Consequences

- **The owner's stack** needs `uv run hv migrate` (0044) once.
- **Passkeys work on the origin's host:**
  - locally, `https://app.hirevion.localhost` through Caddy, and `http://app.hirevion.localhost:3100` (a `.localhost` host is a secure context);
  - in production, the web origin's host.
- **The live checks** with real authenticators (a phone over hybrid transport, Windows Hello, a security key, a password manager) are the owner's hands-on step. The tests use a software authenticator (`identity/fake_authenticator.py`) and Chromium's virtual one.
- **Not here:**
  - attestation vetting and authenticator allow-lists;
  - passkeys for candidates (the desktop app has its own device keys, ADR-0021);
  - conditional mediation (passkey autofill in the email field);
  - an admin removing another user's passkeys (an operator can, in the database);
  - a web page for the SSO-only switch (ADR-0079: the API only).
