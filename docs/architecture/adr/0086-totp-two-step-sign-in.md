# ADR-0086: Two-step sign-in with an authenticator app (TOTP)

- **Status:** Accepted (D4-1)
- **Date:** 2026-12-07
- **Sub-project:** D4 SP-19, enterprise identity. Its first part; D4-2 to D4-5 follow (OIDC, SAML, SCIM, passkeys and SSO-only).
- **Request:** MASTER §14 SP-19 and §6.15: TOTP MFA (moved from SP-02), required for admins, with recovery codes.
- **Plan:** `docs/superpowers/plans/2026-12-06-d4-1-totp-mfa.md`.

## Context

- **Sign-in today:** an email and a password make a server session (opaque token in an HttpOnly cookie, CSRF token beside it; ADR-0013). Wrong passwords count towards a per-email lockout. Sensitive changes ask for the password again (step-up, ADR-0014).
- **What was missing:** a second factor. An organisation admin or a Platform super admin with a guessed or reused password could change everything.
- **D4's order:** TOTP first, because it needs nothing outside the product and every later part (SSO, SCIM, passkeys) sits beside it.

## Decision

### Codes

- **RFC 6238** over RFC 4226: HMAC-SHA1, 6 digits, 30-second steps. This is what every authenticator app reads from an `otpauth://` URI. It is checked against the RFC's own test vectors, and built on the standard library's `hmac`.
- **Drift:** one step either side of the server's clock.
- **Replay:** a code is accepted only for a step later than the last one used (`users.totp_last_step`). The update is conditional, so two requests can't both spend one step.
- **The QR code** is an SVG drawn by `segno` (already in the workspace; now a core dependency). The web app shows it as an image, so nothing in it can run.

### Secrets

- **Sealing:** each user's secret is sealed with AES-256-GCM under `HV_MFA_KEY` (32 random bytes, base64; `hv env-sync` generates it). The associated data is the user's id plus the purpose, so a sealed secret copied to another account doesn't open.
- **Without the key,** set-up answers 503 `mfa-key-missing`. A secret sealed under an earlier key answers 503 `mfa-secret-unreadable`, and an admin must reset it.
- **Exposure:** the plain secret goes only to its own user during set-up. It is never logged and never in an audit entry.
- **A pending set-up** (secret stored, `totp_enabled_at` null) is reused if set-up starts again, under a row lock. A retried request or a second tab then shows the same secret, so the app scanned and the code checked always agree.

### Recovery codes

- **Ten codes** like `k7mq2-x9tfa` (no 0/o, 1/l/i; about 49 bits each). They are shown once, when two-step sign-in is turned on or the codes are replaced.
- **Storage:** only the SHA-256 of the normalised code is stored (lowercase, no separators), in `mfa_recovery_codes`. That table is a tenant table under row-level security, with one row per code.
- **Use:** each code works once. A slow hash isn't needed at this length, because guesses are bounded by the sign-in lockout.

### Who must use it

- **Platform users** (super admins): always.
- **An organisation** sets it in `organization_settings.security.mfa`:
  - `admins`: holders of `org_admin`. This is the default.
  - `everyone`.
  - `optional`.
- **Setting it:** `GET`/`PUT /api/v1/organization/security` (`admin.security.manage`; the PUT steps up and is audited as `organization.security.updated` with before and after). There is no web page for it, because the owner removed the admin settings pages (ADR-0079).
- **When it applies:** at the next sign-in. Sessions already open stay.

### Sign-in

- **Two-step users:** a right password for a user who has two-step sign-in, or must have it, makes **no session**. `POST /auth/login` answers 401 with one of two codes:
  - `mfa-required`;
  - `mfa-enrolment-required`.

  Either way, the problem carries a `challenge`: a single-use `auth_tokens` row (purpose `mfa_challenge`, five minutes, only its hash stored).
- **Lockout:** it isn't reset until the second step passes. Wrong codes and recovery codes count towards it like wrong passwords, so a known password doesn't buy unlimited guesses.
- **`POST /auth/login/mfa`** (`{challenge, code | recovery_code}`, exactly one) does the following:
  - claims the challenge;
  - spends the code's step or the recovery code;
  - creates a new session;
  - audits `auth.login.succeeded` with `{"mfa": "totp" | "recovery_code"}`, plus `auth.mfa.recovery_code_used` with how many are left.

  A wrong code undoes the claim (the transaction rolls back), so the user can try again until the lockout.
- **Set-up at sign-in:**
  - `POST /auth/login/mfa/enrolment` (`{challenge}`) returns the secret, the URI and the QR code;
  - `.../confirm` (`{challenge, code}`) turns two-step sign-in on, returns the recovery codes once, and finishes the sign-in.

  Someone holding only the password could set it up for an admin who never did. That person could already sign in with the password alone before this change, and the admin finds out at their next sign-in (`auth.mfa.enabled` is audited). SSO (D4-2) closes this for organisations that use it.
- **Errors:**
  - 401 `mfa-challenge-invalid`: expired or used; sign in again;
  - 401 `invalid-code`;
  - 429 `rate-limited`;
  - 409 `mfa-enrolment-required` when the second step is attempted before set-up.
- **Limits:** the public routes are rate-limited per IP (`mfa-ip`, 30 a minute) and fail closed when Valkey is down.

### Account

All of these need `account.manage` (every user has it). Set-up, new codes and turning off also step up.

| Route | What it does |
|---|---|
| `GET /auth/mfa` | Status: on or off, since when, whether it is required, and how many recovery codes are left. |
| `POST /auth/mfa/totp` | Starts set-up. Refused with 409 `mfa-already-enabled` when it is on. |
| `POST /auth/mfa/totp/confirm` | Turns it on. Every session of the user ends and this browser gets a new one, because those sessions were made without the second step. |
| `POST /auth/mfa/recovery-codes` | Ten new codes; the old ones stop working. |
| `DELETE /auth/mfa/totp` | Turns it off and deletes the codes. Refused with 409 `mfa-required` while the user must have it. |

**Audit:** `auth.mfa.enabled`, `auth.mfa.disabled`, `auth.mfa.recovery_codes_regenerated`, `auth.mfa.failed`.

### Web

- **Sign-in:** after the password, the form asks for the six-digit code (`inputmode="numeric"`, `autocomplete="one-time-code"`; a space in the middle is fine), with "Use a recovery code".
  - **Set-up required:** it shows the QR code and the key in groups of four, asks for a code, then shows the recovery codes with Copy before going on.
  - **An expired sign-in** goes back to the password, saying why.
- **Account:** a "Two-step verification" card. It shows on or off, since when and the codes left, and offers Set up, New recovery codes and Turn off (after asking). Turn off is hidden when the organisation requires it, and the card says so.

### Development and tests

- **`hv env-sync`** adds `HV_MFA_KEY`.
- **`hv seed-identity`** gives the seeded admins (`org-admin@acme.example.test`, `super@hirevion.example.test`) two-step sign-in. Their secret is derived from `HV_SEED_PASSWORD`: HMAC-SHA256(password, `hirevion-dev-totp:` + email), first 20 bytes.
- **`hv totp <email>`** prints a seeded admin's current code. It refuses other emails and production.
- **The e2e sign-in suite** computes the same codes in Node.
  - Its global setup seeds first.
  - Admins set up during a test keep their key per worker.
  - The steps used are shared between the two workers through a locked file, so no code is replayed.

## Consequences

- **Admins need an authenticator app.** This applies to organisation admins by default and to Platform super admins always. An organisation can relax it (`optional`) or widen it (`everyone`) through the API.
- **The owner's own stack** needs `uv run hv env-sync`, `uv run hv migrate` (0035) and `uv run hv seed-identity`, once. After that, the seeded admins sign in with `hv totp`.
- **Losing `HV_MFA_KEY`** makes every secret unreadable: users with two-step sign-in can then sign in only with a recovery code. Rotating the key isn't built.
- **Not here:**
  - an admin resetting another user's two-step sign-in. Someone who loses both their phone and their recovery codes needs an operator to clear it in the database for now;
  - remembering a device;
  - WebAuthn (D4-5);
  - step-up by code instead of password.
