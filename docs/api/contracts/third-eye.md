# Contract: third-eye pairing

**Provider:** lane D, SP-13. **Consumers:**

- the desktop app (lane B: the pairing screen, using the interview-session token plus DPoP);
- the `third-eye/` phone page (lane D, no account).

## Desktop: issue a pairing — `POST /third-eye/pairings`

- **Body:** `{ "interview_id": "uuid" }`.
- **`201`:**

```json
{
  "pairing_id": "uuid",
  "qr_url": "https://eye.hirevion.localhost/#t=<token>",
  "expires_at": "2026-10-12T05:00:00Z",
  "status": "issued"
}
```

- **The token** has all five of §52's properties:
  - short-lived (2 minutes until it's redeemed);
  - single-use;
  - bound to the interview;
  - bound to the candidate;
  - revocable.
- **The token is in the URL fragment** (`#t=`), which a browser never sends, so it stays out of server and proxy logs; the phone page reads it and spends it with `POST /third-eye/redeem`.
- **Pairing again** revokes the previous pairing and disconnects its phone.

## Desktop: watch the pairing

`GET /third-eye/pairings/{pairing_id}` returns `200`:

```json
{
  "status": "issued | redeemed | connected | disconnected | revoked | expired",
  "expires_at": "…",
  "device": { "platform": "iOS 18 Safari" },
  "connected_at": "…",
  "last_seen_at": "…",
  "video": { "width": 1280, "height": 720, "fps": 15 }
}
```

- **Before the interview,** the desktop polls every 2 s during setup.
- **During the interview,** the status comes through `hv.state` notices and server events (`THIRD_EYE_STATUS`, §91).

`POST /third-eye/pairings/{pairing_id}/revoke` returns `204`.

## Desktop: check the phone's picture (C8-3, ADR-0042)

`POST /third-eye/pairings/{pairing_id}/preview` returns `200` with `{ "livekit_url", "token", "phone_identity": "third-eye-{pairing_id}", "expires_at" }`. The token is hidden and subscribe-only, for the interview's room, and lives ten minutes at most. It answers `409 third-eye-not-connected` unless the pairing is the interview's current, connected one, and `409 interview-not-open` once the interview runs or has ended.

`POST /third-eye/pairings/{pairing_id}/placement` with `{ "person": 0.91, "laptop": 0.77, "confirmed": true }` (the desktop detector's scores, 0 to 1) returns `204` and records the interview event `third_eye_placement_confirmed`. A pairing that isn't connected is `409`; `confirmed` other than `true` is `422`.

## Phone: redeem — `POST /third-eye/redeem`

- **Auth:** none; the token is the credential, and it is spent here.
- **Body:** `{ "token": "<token from the QR URL>", "device": { "user_agent": "…" } }`.
- **`200`:**

```json
{
  "livekit_url": "wss://livekit.hirevion.localhost",
  "participant_token": "eyJ…",
  "participant_identity": "third-eye-<uuid>",
  "expires_at": "…",
  "interview": { "company": "Acme", "job_title": "Backend Engineer" },
  "placement": { "distance_m": 1.5, "angle": "side-rear", "show": ["face", "hands", "desk", "screen"] }
}
```

- **The participant token** can publish one camera track and nothing else: no microphone, no data, no subscribing.
- **Errors:** `410 token-used`, `410 token-expired`, `410 pairing-revoked`.
- **Status reporting:** the phone reports nothing directly. The server sees it connect and disconnect through LiveKit webhooks, which drive the pairing status and the `THIRD_EYE_DISCONNECTED` event.

## Changes

- 2026-10-09: drafted by lane B.
- 2026-10-09: reviewed by lane D. `qr_url` carries the token in the fragment (`/#t=<token>`) instead of the path, as the SP-00 spike's phone page already reads it, so it never reaches a server log. `GET /third-eye/pairings/{pairing_id}` also answers `expires_at`.
- 2026-10-17: implemented by lane D (SP-13, ADR-0040). Additions, all backward compatible:
  - **`GET /third-eye/pairings/{id}`** also answers `pairing_id` and `reconnects`; `device` and `video` are `null` until known; `video.fps` is the page's requested 15 (LiveKit reports only the resolution). The status is `redeemed` once the phone spent the token, `connected` while its camera is published, `disconnected` after it unpublished (a lock) or left.
  - **Redeem** also answers `pairing_id` and a `device_token`, the phone's secret for **`POST /third-eye/rejoin`** (`{ "device_token": "…" }` → the same body with a fresh `participant_token` and `device_token: null`), so a phone locked longer than its 10-minute LiveKit token reconnects without a new QR code. Revoking ends it (`404 pairing-not-found`).
  - **`livekit_url` may be `null`:** connect to the page's own origin, which proxies LiveKit's `/rtc` (both local Caddy sites do).
  - **Errors:** an unknown token is `404 pairing-not-found`; an interview that isn't open is `409 interview-not-open`; an interview without a third eye is `409 third-eye-off`; no media server is `503 media-unavailable`. `POST /third-eye/pairings` with another interview's id is `403 wrong-interview`, and another interview's pairing is `404`.
  - **`THIRD_EYE_STATUS`** (on the interview's stream, §91): `{ pairing_id, status: "redeemed" | "connected" | "reconnected" | "disconnected" | "revoked", platform? }`.
  - **For the desktop (B4):** `start` answers `409 third-eye-required` until a required third eye's camera is live (the waiver still applies); the system check's `third_eye` item is replaced by the server's view (`value` is the pairing's status, `detail` `server-observed: <platform>`), so the desktop needn't test the phone itself. The phone page unpublishes on lock, so `disconnected` arrives within a second or two of a lock; show the QR code again only on `revoked`.
- 2026-12-22: the phone page reconnects by itself for as long as it is open (C9).
  - **`POST /third-eye/rejoin`** answers `410 interview-over` once the interview has ended (it was `410 pairing-revoked`), so the phone says the interview is over instead of asking for a new code. `410 pairing-revoked` and `404 pairing-not-found` still mean "scan a new QR code"; every other failure means "try again".
  - **A phone call** (or another app) that takes the camera makes the page unpublish at once, so `disconnected` arrives as fast as for a lock, and `reconnected` when the phone gives the camera back.
  - **A quick reconnect:** an `unpublished` delivery that names a track the phone has already replaced is ignored, so the status can't stick at `disconnected` while the new camera is live.
