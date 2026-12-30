# Contract: candidate sign-in and desktop releases

**Provider:** lane A, SP-07c. **Consumer:** the desktop app (lane B, SP-08). The README holds the conventions.

## Sign in — `POST /candidate-auth/login`

- **Auth:** none, but it needs a `DPoP` proof (no `ath`). The proof's key becomes the device key.
- **Body:**

```json
{
  "email": "asha@example.test",
  "password": "…",
  "app": { "version": "1.4.0", "channel": "stable", "os": "Windows 11 26200", "arch": "x64" },
  "device": { "name": "ASHA-LAPTOP" }
}
```

The server checks §28's six items in this order. A failure answers with the code shown:

| # | Check | Failure |
|---|---|---|
| 1 | App version ≥ the channel's minimum | `426 app-update-required` with `minimum_version` and `download_url` |
| 2 | Candidate account exists, is active, and the password matches | `401 invalid-credentials` (also for unknown emails); `423 account-locked` with `Retry-After` |
| 3 | At least one assigned interview that is invited, in progress or interrupted | `403 no-interview` |
| 4 | That interview's job is open (not closed or archived) | `403 job-closed` |
| 5 | Its status allows starting or resuming | `403 interview-not-available` with `interview_status` |
| 6 | It hasn't expired (window end > now) | `403 interview-expired` with `expired_at` |

Checks 3 to 6 consider every assigned interview: the login succeeds if any one interview passes all of them. The answer lists only the interviews that pass.

**200, signed in:**

```json
{
  "status": "ok",
  "access_token": "eyJ…",
  "token_type": "DPoP",
  "expires_in": 600,
  "refresh_token": "rt_…",
  "refresh_expires_in": 28800,
  "candidate": { "id": "uuid", "name": "Asha Rao", "email": "asha@example.test", "locale": "en-IN" },
  "organization": { "id": "uuid", "name": "Acme", "support_email": "help@acme.example.test" },
  "interviews": [
    {
      "id": "uuid",
      "job_title": "Backend Engineer",
      "status": "invited",
      "starts_at": "2026-10-12T04:30:00Z",
      "expires_at": "2026-10-13T18:29:59Z",
      "duration_minutes": 45,
      "third_eye": "optional",
      "proctoring_level": "standard",
      "coding": true,
      "attempt": "available",
      "reconnect_until": null
    }
  ]
}
```

- **`attempt`** (one attempt, C8-9): `available` (start it), `not_open` (wait for the window), `reconnect` (rejoin it, once, from the laptop that started it; while interrupted, `reconnect_until` is when that window closes), or `elsewhere` (another laptop started it). A used attempt isn't listed.
- **`choose_time_at`** (ADR-0122): only for an interview whose time the candidate chooses first: the portal page where they do that, until `expires_at`. Its `attempt` is `not_open`, and its session token is refused with `409 time-not-chosen`.

**200, a one-time code is needed.** This happens when the organisation requires a code on new devices and this key hasn't been seen:

```json
{ "status": "otp_required", "challenge_id": "uuid", "sent_to": "a***@example.test", "expires_in": 600 }
```

## One-time codes

- **`POST /candidate-auth/otp/verify`**
  - Body: `{ "challenge_id": "uuid", "code": "123456" }`, with a `DPoP` proof from the same key.
  - `200`: the same body as a successful login.
  - Errors:
    - `400 otp-invalid` with `attempts_left`;
    - `410 otp-expired`;
    - `429 otp-attempts-exceeded` (after 5 tries the challenge is dead).
- **`POST /candidate-auth/otp/resend`**
  - Body: `{ "challenge_id": "uuid" }`.
  - `202`. At most once every 60 s, otherwise `429`.

## Tokens

- **`POST /candidate-auth/refresh`**
  - Body: `{ "refresh_token": "rt_…" }`, with a `DPoP` proof from the same key.
  - `200`: `{ "access_token", "token_type": "DPoP", "expires_in", "refresh_token", "refresh_expires_in" }`. The refresh token rotates, and the old one is dead.
  - Errors:
    - `401 refresh-invalid`;
    - `401 refresh-reused` (the family is revoked; the user signs in again);
    - `426 app-update-required`.
- **`POST /candidate-auth/logout`**
  - Auth: `Authorization: DPoP <access token>` plus a proof.
  - `204`. Revokes the refresh family.
- **`GET /candidate-auth/me`**
  - Auth: access token plus a proof.
  - `200`: `{ candidate, organization, interviews }`, as in the login answer. The desktop refreshes its interview list with it.

## Interview-session token — `POST /candidate-auth/interviews/{interview_id}/session-token`

- **Auth:** access token plus a proof.
- **`200`:**

```json
{
  "session_token": "eyJ…",
  "token_type": "DPoP",
  "expires_at": "2026-10-12T05:30:00Z",
  "interview": { "id": "uuid", "status": "invited", "starts_at": "…", "expires_at": "…", "duration_minutes": 45 }
}
```

- **Errors:**
  - `409 interview-not-open` with `starts_at` (the window hasn't started);
  - `410 interview-expired`;
  - `403 interview-not-available` with `interview_status` (an ended interview still answers `200` to the laptop that took it, for 7 days, so what is left of its recording can be uploaded; every other call refuses an ended interview);
  - `409 interview-other-device` (another laptop started the interview; C8-9);
  - `409 resume-limit-reached` (its one reconnect is used or its window passed);
  - `404 interview-not-found` (not this candidate's).
- **The token's claims:** `sub` (the candidate account), `org`, `interview_id`, `scope: "interview"` and `cnf.jkt`. Its `exp` is the earliest of the window end plus the interview's duration (so an interview started late in its window can finish), now + 4 hours, and the refresh family's end.

## From a browser — `/candidate-auth/browser/*` (Q132; ADR-0164)

For an interview taken in a browser, on a Mac or Linux. The rules are the app's; the client is a kind of its own, and the route decides which: a device key that signed in here is a browser's for good, and is refused by the app's routes (and the other way round).

| Call | Differs from the app's |
|---|---|
| `POST /candidate-auth/browser/login` | Body `{ "email", "password", "browser": { "name": "Firefox 141", "os": "macOS" } }`: no app version, so no `426`. The answer has no `refresh_token`. |
| `POST /candidate-auth/browser/otp/verify`, `/otp/resend` | The same bodies; `verify` answers like `login`. |
| `POST /candidate-auth/browser/refresh` | No body: the refresh token is the cookie's. Answers `{ access_token, token_type, expires_in }`. |
| `POST /candidate-auth/browser/logout` | Also takes the cookies away. |

- **The refresh token** is only ever in `__Host-hv_interview_refresh` (`HttpOnly`, `Secure`, `SameSite=Strict`). Without the browser's own key (P-256, not extractable) it is worth nothing.
- **CSRF:** these routes take only the candidate host's `Origin`, and `X-CSRF-Token` equal to the readable cookie `__Host-hv_interview_csrf`, as the portal does. The first sign-in has no token yet; the `Origin` still counts.
- **`403 browser-not-allowed`:** none of the candidate's interviews may be taken in a browser (sign-in), or this one may not (session token, `start`). An interview that needs the app is listed with `"attempt": "needs_app"`.
- Every other call is the ordinary route with the ordinary DPoP-bound tokens, sent without cookies.

## Desktop releases

- **`GET /desktop/releases/check?version=1.4.0&channel=stable&arch=x64`**
  - Auth: none.
  - `200`:

```json
{
  "status": "ok | update-available | update-required",
  "latest": { "version": "1.5.0", "notes": "…", "published_at": "…" },
  "minimum_version": "1.3.0",
  "download_url": "https://downloads.hirevion.localhost/…"
}
```

  - Rollout percentages are applied per device, by hashing the `jkt` from an optional `DPoP` proof. Without a proof, the device counts as outside any partial rollout.
- **`GET /desktop/update-manifest/{target}/{arch}/{current_version}`**
  - The Tauri v2 updater format. `200`:

```json
{ "version": "1.5.0", "notes": "…", "pub_date": "2026-10-14T00:00:00Z",
  "platforms": { "windows-x86_64": { "signature": "<minisign signature>", "url": "https://…/AI-Interview_1.5.0_x64-setup.nsis.zip" } } }
```

  - `204` when no update applies.
  - The updater refuses a downgrade.

## Changes

- 2026-12-23 (audit Q132; ADR-0164): added `/candidate-auth/browser/*`, `browser-not-allowed` and the `attempt` `needs_app`. The app's own calls didn't change.
- 2026-10-09: drafted by lane B.
- 2026-10-09: reviewed by lane A; no field changes. Clarified: a missing or malformed `DPoP` proof is `401 dpop-invalid`, like a replayed one; the server doesn't ask for nonces yet (`use-dpop-nonce` is reserved). Access tokens carry `iss`, `aud` (`hirevion-desktop`), `sub`, `org`, `scope`, `cnf.jkt`, `iat`, `exp` and `jti`; the desktop never needs to read them.
- 2026-10-09: lane A, while building it (SP-07c):
  - `interview-not-available` carries `interview_status`, not `status`: RFC 9457 already uses `status` for the HTTP status.
  - A missing, expired or revoked token (signed out, or its family revoked for reuse) is `401 token-invalid`, with `WWW-Authenticate: DPoP error="invalid_token"`; the desktop refreshes once, then signs in again.
  - The session token lasts until the window's end plus the interview's duration (not just the window's end), so an interview started late in its window can finish; `404 interview-not-found` for an interview that isn't the candidate's.
  - `refresh` reads the app version from the `User-Agent` (README "App identity") for its `426`.
