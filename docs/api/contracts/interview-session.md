# Contract: the interview session

**Provider:** lane C, SP-09; the system-check and consent storage can land with SP-09a. **Consumer:** the desktop app (lane B, SP-08). Every call uses the interview-session token plus a DPoP proof (see the README).

## Before the interview

### Briefing — `GET /interviews/{id}/briefing`

What the desktop shows before the system check: §30's instructions and the itemised consent notice.

```json
{
  "instructions": ["Find a quiet, well-lit room.", "…"],
  "mandatory_checks": ["camera", "microphone", "speaker", "screen_capture", "network"],
  "notice": {
    "version": "2026-12-23",
    "groups": [ { "key": "hold", "title": "To hold the interview and assess it", "text": "…" }, … ],
    "items": [ { "purpose": "camera", "group": "fair", "text": "…", "required": true }, … ],
    "rights": ["You can take back any of this later, …"],
    "policies": [ { "key": "privacy", "title": "Privacy policy", "version": "2026-12-23", "body": "…markdown…" }, … ],
    "declined": []
  },
  "accommodations": { "requested": [], "approved": [] },
  "kept_days": { "recordings": 90, "report": 365 },
  "third_eye": "optional",
  "app_rules": { "blocked": [ { "match": "publisher", "value": "…", "category": "remote_access" } ], "allowed": [] },
  "open_apps": "close"
}
```

- **`notice`** (ADR-0128): `groups` are the purposes a candidate agrees to one by one (`hold`, `fair`, `record`); each item names its group. `required: false` means the candidate may refuse it and still take the interview. `declined` names what they refused before, so a reopened app shows their answer. `policies` are the texts as they are now, for reading in the app.
- `kept_days` (C8-43, ADR-0104) is how long the organisation keeps the recordings and the report, from its retention policy. The Terms show it beside what is recorded. Missing (an older server) means the app doesn't say.
- `app_rules` has the shape of the proctor session's (proctoring.md): the rules the interview will report `BLOCKED_PROCESS_DETECTED` with. The desktop asks the candidate to close the running apps they block before Start. It is `null` when the interview's policy doesn't check processes.
- `open_apps` (C8-29, ADR-0088): `close` means Start waits until the running apps are closed; `allow` (a test server, set by `HV_INTERVIEW_OPEN_APPS`) lets the candidate go on with them open. A production server always says `close`. Missing (an older server) means `close`.

### System checks — `POST /interviews/{id}/system-checks`

Body:

```json
{
  "app_version": "1.4.0",
  "os": "Windows 11 26200",
  "results": [
    { "check": "camera", "status": "pass", "value": "Integrated Webcam 1280x720@30", "detail": null },
    { "check": "microphone", "status": "pass", "value": "-18 dBFS peak" },
    { "check": "speaker", "status": "pass" },
    { "check": "screen_capture", "status": "pass", "value": "2 displays" },
    { "check": "network", "status": "pass", "value": "24 Mbps up, 35 ms round trip, 3 ms jitter, 0% lost, sound ok" },
    { "check": "cpu", "status": "pass", "value": "8 logical, 23% busy" },
    { "check": "memory", "status": "pass", "value": "6.1 GB free" },
    { "check": "disk", "status": "pass", "value": "41 GB free" },
    { "check": "displays", "status": "warn", "value": "2" },
    { "check": "privacy", "status": "pass", "value": "camera and microphone allowed" },
    { "check": "third_eye", "status": "skipped" },
    { "check": "media_foundation", "status": "pass", "value": "H.264 encoder present" },
    { "check": "webview2", "status": "pass", "value": "131.0.2903.86" }
  ]
}
```

- **Check names:** §29's eleven, plus `media_foundation` and `webview2`.
- **`status`:** one of `pass`, `warn`, `fail` or `skipped`.
- **`201`:** `{ "id": "uuid", "passed": true, "failed_mandatory": [] }`. Which checks are mandatory comes from the interview's policy, and `passed` is false when a mandatory one isn't `pass`.

- **`network`** is measured (below). A connection slower than recommended is a warning for the candidate, but the desktop sends `pass` with the measurement in `value` and the reason in `detail`: a warning on a mandatory check would refuse `start`, and only a connection the voice can't use may do that.

- **From a browser** (Q132; ADR-0164): `privacy`, `media_foundation` and `webview2` are not asked, and leave `mandatory_checks`. `displays`, `cpu`, `memory` and `disk` may be `skipped` where the browser doesn't say; that neither passes nor fails. `screen_capture` with the value `surface-unknown` means that the browser didn't say whether the whole screen is shared (Firefox). `start` writes what wasn't checked on the session (`not_checked`), by the server's own rule.

### The measured network check (Q19, ADR-0110)

Both calls take the interview-session token, work only while the interview may still start (`409` or `410` as for the other calls here), and store nothing.

| Call | Body | Answer |
|---|---|---|
| `POST /interviews/{id}/network-check/upload` | random bytes, `application/octet-stream`, 4 MiB at most | `200 { "received_bytes": 1048576, "duration_ms": 412 }` |
| `POST /interviews/{id}/network-check/room` | — | `200 { "livekit_url", "sender_token", "receiver_token", "expires_at" }` |

- **Upload:** the server counts the bytes as they arrive and drops them. `duration_ms` is from the body's first byte to its last at the server; the desktop works out the speed from it. `413` over 4 MiB, `408 upload-too-slow` when it takes too long.
- **Room:** a room of its own that the desktop joins twice: one side sends a test tone, the other must hear it, so sound has crossed the network and the media server both ways. The tokens allow that and nothing else, last minutes, and the room closes by itself. The interviewer never joins it.
  - `livekit_url` and the tokens are `null` where the server has no real media server (development with the fake one): the desktop then skips the sound test and says so in `value`.
  - `503 media-unavailable` is a fault on our side, so the desktop warns and doesn't hold the candidate for it.
- **Limits** (`429` with `Retry-After`): 24 uploads and 8 rooms a minute for an interview; 240 and 120 for an address.
- **Round trip, jitter and loss** need no call of their own: the desktop times `GET /time` and reads WebRTC's figures in the test room.
- **What the numbers mean** is in one file, `hirevion_core/interviews/computer_requirements.json`, which the invitation email and the portal print too.

### The app check — `POST /interviews/{id}/app-check` (Q127, ADR-0115)

The server asks the app what it is: while the candidate prepares, at Start, and every ten minutes during the interview.

- **The number:** `POST /interviews/{id}/app-check/challenge` answers `{ "nonce": "…" }`, good once, for three minutes, for this interview and this device key. During the interview it comes in the heartbeat's answer instead (`app_check`, [proctoring.md](proctoring.md)).
- **Body:** `{ "statement": "<compact JWS>" }`, header `{ "typ": "hv-app-check+jwt", "alg": "ES256", "jwk": … }`, signed with the device's DPoP key, with the claims:

```json
{ "nonce": "…", "interview_id": "uuid", "version": "1.4.0", "channel": "stable", "arch": "x64",
  "executable_sha256": "<64 hex>", "signature": "valid | none | invalid | unknown", "debugger": false,
  "environment": ["WEBVIEW2_USER_DATA_FOLDER"], "iat": 1797000000.2, "clock": 1797000031.7 }
```

- **`iat`** is the server's time as the app knows it (within 120 s); **`clock`** is the computer's own clock, uncorrected. **`environment`** holds names only, never values.
- **`200`:** `{ "outcome": "verified | outdated | unknown_build | altered", "reasons": ["…"], "may_start": true, "minimum_version": null, "download_url": null }`. `minimum_version` comes with `outdated`; `download_url` with everything but `verified`, when the channel has one.
- **`may_start: false`:** the desktop stops there: the update page for `outdated`, "install the app again" for the others. A production server begins only with `verified`. Once the interview has begun it is always `true`: nothing keeps a candidate from rejoining.
- **Errors:** `422 app-check-invalid` (not a statement, another key, another interview); `422 app-check-stale` (too old, or its number was used or ran out: ask for a new one).
- **Limit:** 20 of each a minute per interview.

### Consents — `POST /interviews/{id}/consents`

- **Body:** `{ "notice_version": "2026-12-23", "items": [ { "purpose": "camera", "accepted": true }, … ] }`, with an answer for every item of the notice.
- **Purposes:** §83's ten (`camera`, `microphone`, `screen`, `audio`, `video`, `third_eye`, `transcript`, `coding_activity`, `system_telemetry`, `proctoring_events`) and `ai_evaluation`.
- **`201`:** `{ "id": "uuid", "complete": true, "missing": [] }`.
- **Refusing a required item** makes `complete` false. The desktop then offers the accommodation request.
- **Refusing an optional item** changes the interview's own policy (ADR-0128): `state.records` no longer names that recording, and `third_eye` becomes `off`. The answer can be changed until the interview starts.
- **The desktop's form:** one box for each group and one for each optional item, none ticked in advance.
- The server keeps the words shown, the notice's version and each policy's version.

### Accommodation request — `POST /interviews/{id}/accommodations`

- **Body:** `{ "kinds": ["extended_time", "breaks", "assistive_technology", "relaxed_gaze", "third_eye_waiver"], "note": "…" }`.
- **`201`:** `{ "id", "status": "requested" }`. A recruiter approves it in the web app.

## The interview

### Start — `POST /interviews/{id}/start`

- **Body:** `{ "system_check_id": "uuid", "consent_id": "uuid" }`. Both are needed at the first start; a resume may send `{}` and the first start's are used (C8-9: a reconnect must fit its 2-minute window).
- **`200`:**

```json
{
  "livekit_url": "wss://livekit.hirevion.localhost",
  "room": "iv-<uuid>",
  "participant_identity": "candidate-<uuid>",
  "participant_token": "eyJ…",
  "token_expires_at": "…",
  "state": {
    "status": "in_progress",
    "started_at": "…",
    "deadline_at": "…",
    "remaining_seconds": 2700,
    "third_eye": "optional",
    "workspace": "none",
    "question": null,
    "voice": "waiting",
    "stage": "start",
    "message": null,
    "notice": null,
    "records": ["screen", "camera", "mic"]
  }
}
```

- **`state.records`** (ADR-0128): what the desktop records. It never starts a recorder that isn't named. Missing (an older server) means all of them.

- **`question`:** the open question, in `hv.state`'s shape; `null` until the agent begins.
- **`stage`:** PRD §35's stage.
- **`message`:** what the AI said last: its acknowledgement and the question, or an FAQ answer.

- **What the participant token allows:** publishing the microphone, the camera and a screen-preview track, and sending and receiving data on the topics below. It allows nothing else.
- **Resuming:** calling start again after a disconnect resumes the same interview, by the resume policy, and returns `"status": "in_progress"`.
- **One attempt (C8-9, ADR-0049):** a new interview's resume policy is `{grace_seconds: 120, max_interruptions: 1, pause_timer: false, same_device: true}`:
  - the first start binds the interview to the session token's DPoP key;
  - one reconnect, within 2 minutes of the drop, from that laptop, with the clock running;
  - a start while the interview is still `in_progress` (a repeated start, or an app restarted before the drop was seen) is answered again without counting; only the drop LiveKit reports counts;
  - a second drop, or the window passing, completes the interview with the reason `left_early`, and it is evaluated.
  
  Interviews assigned before keep their snapshot's policy.
- **Errors:**
  - `503 media-unavailable` (no media server; retry);
  - `409 checks-incomplete`;
  - `409 consents-missing`: also when a policy changed materially since the answer; show the briefing's notice again;
  - `409 third-eye-required` (the policy needs a paired phone);
  - `409 app-check-needed`, `409 app-outdated`, `409 app-not-verified` (the app check, only before the first start and where the server requires it);
  - `409 interview-not-open`;
  - `410 interview-expired`;
  - `409 resume-limit-reached` (the one reconnect is used or its window passed);
  - `409 interview-already-taken` (completed, evaluated or abandoned);
  - `409 interview-other-device` (another laptop started it);
  - `409 interview-in-use` (the candidate is still in the room);
  - `403 browser-not-allowed` (the session is a browser's, and the interview needs the app).
- **Before the interview** (briefing, system checks, consents, accommodations): the same `interview-already-taken`, `resume-limit-reached`, `interview-other-device`, `interview-not-open` and `interview-expired` refusals apply, so a cached session token never reopens a taken interview.

### Data channel topics (LiveKit, reliable, JSON)

**`hv.state`** goes from the agent to the desktop:

```json
{
  "voice": "listening | thinking | speaking | waiting | paused | ended | error",
  "question": { "id": "uuid", "index": 3, "text": "…", "type": "coding", "time_limit_seconds": 600,
                "workspace": "none | code", "languages": ["python"] },
  "remaining_seconds": 1830,
  "notice": null
}
```

- **`question.index`** counts every question put to the candidate from 0, the introduction and the follow-ups included; the desktop shows it as "Question {index + 1}".
- **Captions** use LiveKit's transcription stream; there's no separate topic.
- **`notice`** carries proctoring nudges, for example `{ "kind": "camera_covered" }`, and the microphone check, `{ "kind": "microphone", "id": "uuid", "text": "We can't hear you. …" }`: show `text`, once for each `id`.
- **Silence** (ADR-0109): the agent prompts at 12 s of quiet, repeats the question at 30 s, sends the microphone notice at 60 s, and closes the question at 90 s. After two questions in a row like that it ends the interview. The desktop needs no timer of its own; "I need a moment" (`need_a_moment`) makes every step wait longer.
- **Requests** ("can you hear me?", "can I have a hint?", "I'd like to stop", a question about the job) are answered aloud. `question` stays the same, so the same question can be spoken about several times.

- **`waiting_until`** (ADR-0116): the interview waits for a person's help until then at most; `null` when it doesn't. The state's clock stands still, so the desktop stops its own countdown while it is set. `GET /session`'s state has it too.
- **`interviewer_away`** (ADR-0166): no interviewer has come yet, or the one before crashed. The state's clock stands still until one comes, and `voice` is `paused`. With nobody in the room no `hv.state` is sent, so a desktop that has heard nothing for 10 s asks `GET /session`.

**`hv.control`** goes from the desktop to the agent: `{ "action": "done_answering" | "repeat" | "need_a_moment" | "help" }` (`help`: the candidate asked for a person or is ready to go on, so look at the state now), or:

- `{ "action": "audio_gap", "seconds": 4.2 }`: the interviewer's voice didn't reach the candidate for that long while the interviewer was speaking (1.5 s or more without a packet), or the connection was made again in the same room (0.5 s or more). It is sent once per gap, when the gap is over. The interviewer says again what may have been missed; if the candidate was speaking, it tells them their answer so far is kept (ADR-0113). The seconds are added to the question's time limit, at most 120 for one question; `seconds` that isn't a finite number, or under 0.5, is ignored. The message is never evidence. An agent that doesn't know the action ignores it.

### The other interview endpoints

| Call | Body | Answer |
|---|---|---|
| `GET /interviews/{id}/session` | — | `{ "state": {…, as in start} }` (for recovery after a restart; the clock offset comes from `GET /time`) |
| `POST /interviews/{id}/workspace` (the coding question's draft) | `{ "question_id", "kind": "code", "language": "python", "content": "…" }` | `202` |
| `POST /interviews/{id}/complete` | `{ "reason": "finished" \| "candidate_ended" }` | `200 { "status": "completed" }` |

- **After completion:** the desktop drains its upload queue (recordings.md) before saying it's safe to close.
- **Coding:** the coding console (the question, one submission, integrity events) is [coding.md](coding.md). Drafts still go to `POST /workspace`. Nothing is executed.
- **Every answer is spoken,** a coding question's too: what the candidate says while coding is transcribed and read with the code. There is no endpoint for a typed answer (ADR-0104).

### Live help (Q69, ADR-0116)

The candidate's side, with the interview-session token. Every call answers with the same body:

```json
{
  "help": {
    "id": "uuid", "status": "waiting | seen | answered | closed", "reason": "sound",
    "created_at": "…", "overdue": false, "waiting_until": "… | null",
    "messages": [{ "id": "uuid", "sender": "candidate | team", "author": "Priya Nair | null", "text": "…", "sent_at": "…" }]
  },
  "company": "Acme", "support_email": "hr@acme.example | null", "waiting_until": "… | null"
}
```

| Call | Body | What it does |
|---|---|---|
| `POST /interviews/{id}/help` | `{ "reason": "sound \| camera \| computer \| interview \| other", "note": "… \| null", "pause": true }` | `201`. Tells the hiring team at once. A running interview waits when `pause` is true and it has waiting time left. While a request is open, asking again adds the note to it. |
| `GET /interviews/{id}/help` | — | The latest request; `help` is `null` before the first. Read it every 4 s while it is open. |
| `POST /interviews/{id}/help/messages` | `{ "text": "…" }` (1000 characters) | `201`; `409 help-closed` when it is over. |
| `POST /interviews/{id}/help/continue` | — | The interview goes on; the conversation stays open. |
| `POST /interviews/{id}/help/close` | — | No more help is needed; a waiting interview goes on. |

`overdue` means that nobody has answered in two minutes: show `support_email` too. The hiring team's side needs `interviews.manage` and reaches only its own interviews: `GET /help-requests/waiting`, `GET /interviews/{id}/help-requests`, `GET /help-requests/{id}`, and `POST /help-requests/{id}/seen`, `/messages`, `/more-time` (`409 help-no-more-time`) and `/close`.

### Reporting a technical problem (SP-23; ADR-0174)

With the interview-session token, in any state of the interview:

| Call | Body | What it does |
|---|---|---|
| `POST /interviews/{id}/problem-reports` | `{ "agreed_to": "1", "client": "app \| browser", "app_version": "1.4.0", "os": "Windows 11 …", "note": "…", "log": "…" }` (`note` 1000, `log` 200,000 characters) | `201` `{ "reference": "IV-0042-1", "kept_until": "…" }`. Tells the hiring team. |

- **`log` is exactly the text that was shown to the candidate,** and `agreed_to` the version of the words beside the box they ticked. `422 not-agreed` for any other version, `422 nothing-to-send` without a note and a log, `409 too-many-reports` after 20 reports, and five reports in ten minutes.
- The client removes personal data before it shows the text; the server does so again. A report is deleted after 30 days.
- The hiring team (`interviews.manage`, its own interviews): `GET /interviews/{id}/diagnostics`, `GET /interviews/{id}/diagnostics/file` (an attachment without the candidate's name or message, with the logs; audited), `GET /problem-reports/{id}/log` (each look audited) and `POST /problem-reports/{id}/close`.

## Who takes the interview (Q124; ADR-0162)

Only when the interview asks for it (`briefing.identity_check.mode`), after the consents `identity_photo` and `identity_document`, and before `start`. A person compares the pictures later; nothing here compares faces.

| Call | Body | What it does |
|---|---|---|
| `POST /interviews/{id}/identity-photos` | `{ "kind": "face \| document \| start \| middle \| end", "image": "<JPEG in base64, ≤ 700 KB>", "document_type": "driving_licence \| voter_id \| pan_card \| passport \| other \| aadhaar", "covered": true, "quality": { "brightness": 0.5, "sharpness": 140, "faces": 1 } }` | `201` with `identity_check` as it is now. `face` and `document` before the start, and a new one replaces the last; the three stills while it runs (`state.identity_stills`): the first `start` and `middle` stay, the newest `end` does. |
| `POST /interviews/{id}/identity-other-way` | — | The candidate shows who they are to a person instead; `start` no longer waits for photos. |

- `identity_check` is `{ mode: "off \| photo \| photo_and_id", documents: [...], taken: [...], other_way: bool }`. After a refusal `mode` is what is left.
- `start` answers `409 identity-check-missing` until the photos are there, refused, or `other_way` is chosen.
- Refusals: `409 consents-missing` (no yes to that photo), `409 photo-not-asked`, `409 interview-started` / `interview-not-running`, `422 invalid-photo`, `422 photo-size`, `422 document-not-accepted`, `422 number-not-covered` (an Aadhaar card without its number covered), `413 photo-too-large`, `503 identity-key-missing`; 40 photos in 10 minutes per interview.
- The team: `GET /interviews/{id}/identity-check`, `GET …/identity-check/photos/{photo_id}` (`image/jpeg`, `no-store`, each look audited; `reports.proctoring.view`), `POST …/identity-check/decision` `{ outcome: "same_person \| not_sure \| different_person", method: "photos \| another_way", note }` (`interviews.manage`). The organisation: `GET`/`PUT /organization/identity-check` `{ mode, accept_aadhaar }` (`admin.proctoring.manage`).

## Changes

- 2027-01-01 (SP-23; ADR-0174): added `POST /interviews/{id}/problem-reports` and the hiring team's technical history.
- 2026-12-30 (audit Q154; ADR-0166): added `interviewer_away` to the state and to `hv.state`.
- 2026-12-23 (audit Q132; ADR-0164): **an interview in a browser.** The system check's rules for one (above) and `start`'s `browser-not-allowed`. The app check isn't asked of a browser: there is no released program to compare. For the hiring team: `PUT /interviews/{id}/browser` `{ "allowed": true }` (`interviews.manage`), until the interview starts; `422 browser-not-offered`, `409 interview-started`.
- 2026-12-23 (audit Q59; ADR-0161): **the interview's language.** The briefing gains `language` (`{code, name, own_name}`; `en` or `hi`) and `language_choices`, the languages the candidate may still choose (empty when the recruiter set it, or the interview has started). New: `PUT /interviews/{id}/briefing/language` `{language}` (session token) answers the briefing in that language; `409 language-fixed` or `interview-started`, `422 unknown-interview-language`. For the hiring team: `PUT /interviews/{id}/language` (`interviews.manage`). A quote in an evaluation may carry `translation`, an English reading that is not evidence.
- 2026-12-24 (audit Q124; ADR-0162): added the photos of who takes the interview: `identity_check` in the briefing, `identity_stills` in the state, two calls, two consent purposes, and `start`'s `identity-check-missing`.

- 2026-12-23 (audit Q69; ADR-0116): added live help, `waiting_until` in the state and in `hv.state`, and `hv.control`'s `help`.
- 2026-12-23 (audit Q127; ADR-0115): added `POST /app-check/challenge` and `POST /app-check`; `start` can refuse with `app-check-needed`, `app-outdated` or `app-not-verified`.
- 2026-12-22 (audit Q19, Q21; ADR-0110): added `POST /network-check/upload` and `POST /network-check/room`, and `hv.control`'s `audio_gap`. The `network` check's `value` has the measured figures, and a slow connection is sent as `pass`.
- 2026-12-22 (C8-43, ADR-0104): **every answer is spoken; code is the only thing typed.** Removed: `POST /answer`, `GET /workspace/{question_id}`, the `whiteboard` workspace, `answer_mode` in the briefing and the state, and the `text_answers` accommodation. Added: `kept_days` in the briefing. The entries below about them are history.
- 2026-10-09: drafted by lane B.
- 2026-10-09: reviewed by lane C.
  - Added `GET /interviews/{id}/briefing`: the instructions, mandatory checks and consent notice the desktop shows before the system check (§30), so their text comes from the server.
  - The session state gains `answer_mode` (`voice`, or `text` when the text-answer accommodation applies).
  - `POST /interviews/{id}/answer` answers `202` with the latest `state`.
  - A consent whose `notice_version` isn't the current one is `409 notice-outdated` (fetch the briefing again); an unknown check name is `422 unknown-check`.
- 2026-10-09: implemented by lane C (SP-09; ADR-0030).
  - The state also carries `question`, `voice`, `stage`, `message` and `notice`, so text mode and recovery after a restart need no data channel.
  - `voice` gains `error` (§33's Error: speech recognition or synthesis failed and the agent is falling back).
  - New refusals:
    - `POST /answer` for a question that isn't open is `409 question-not-current`;
    - a consent purpose outside §83's ten is `422 unknown-purpose`;
    - a workspace over 256 KB is `413 workspace-too-large`;
    - `start` without a media server is `503 media-unavailable`.
  - `POST /answer` accepts typed answers in voice mode too; the agent then speaks the next question.
  - Rate limits: 30 answers or workspace snapshots a minute per interview.
- 2026-10-23: lane C (C6, SP-16; ADR-0033). The coding question is answered in a plain text console and never run: see [coding.md](coding.md). The AI now says "type your answer in the text box … press Submit"; a submission closes the question, and so does its time limit, when the last `POST /workspace` draft becomes the final code.
- 2026-11-15: a `system_design` question opens the `whiteboard` workspace, a plain-text notes pad on the desktop (ADR-0041).
- 2026-11-21: the briefing carries `app_rules` for the apps-to-close check before Start (C8-6, ADR-0046).
- 2026-12-22 (C9, ADR-0109): `hv.state` can carry a `microphone` notice; nothing else in the wire format changed. A question can now close, and the interview end, after silence. The recruiter's `GET /interviews/{id}/transcript` gains `ended_reason`, `candidate_questions` and each answer's `integrity`.
- 2026-12-07: the briefing carries `open_apps`, the server's word on whether Start waits for the apps (C8-29, ADR-0088).
- 2026-12-23 (C9, ADR-0128): consent per purpose. The briefing's notice gains `groups`, `items[].group`, `rights`, `policies` and `declined`; `ai_evaluation` is an eleventh purpose; the state gains `records`. New: `GET /portal/consent`, `POST /portal/consent/{id}/withdraw`, `GET /portal/policies/{key}?version=` and, for the hiring team, `GET /interviews/{id}/consent`.
