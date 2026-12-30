# Contract: proctoring from the desktop

**Provider:** lane C, SP-14. **Consumer:** the desktop app (lane B: SP-11 native monitoring, SP-15a/15b on-device vision). Every call uses the interview-session token plus a DPoP proof.

The desktop reports what it observes; the server decides severity and raises alerts (master plan §6.12). Event names are §55's plus the master plan's additions.

## Open a proctor session — `POST /proctoring/session` (PRD §90)

- **Body:** `{ "interview_id": "uuid", "app_version": "1.4.0" }`.
- **`200`:**

```json
{
  "proctor_session_id": "uuid",
  "policy_version": 3,
  "level": "standard",
  "checks": ["face", "focus", "gaze", "phone", "processes", "displays"],
  "thresholds": { "FACE_ABSENT": { "warn_after_ms": 5000, "critical_after_ms": 30000 } },
  "app_rules": {
    "blocked": [ { "match": "publisher", "value": "Example Corp", "category": "remote_access" } ],
    "allowed": [ { "match": "path", "value": "C:\\Windows\\System32\\Narrator.exe" } ]
  },
  "single_display": false,
  "heartbeat_seconds": 5,
  "batch_max_events": 100,
  "accommodations": ["relaxed_gaze"]
}
```

- **Rule matching:** each rule matches on `name`, `path`, `publisher`, `signature`, `hash` or `window_title`. A rule never matches on the name alone without another attribute, except in an allow list.
- **Repeat calls** with the same interview return the same session (after a restart).

## Events — `POST /proctoring/events` (PRD §90)

Body:

```json
{
  "proctor_session_id": "uuid",
  "events": [
    {
      "seq": 41,
      "event": "APPLICATION_FOCUS_CHANGE",
      "source": "native",
      "started_at": "2026-10-12T05:01:02.120Z",
      "duration_ms": 3400,
      "confidence": 1.0,
      "evidence": [ { "type": "snapshot", "blob_path": "…/evidence/41-screen.jpg" } ],
      "details": { "previous_app": "AI-Interview.exe", "new_app": "chrome.exe", "window_title": "…" }
    }
  ]
}
```

- **Fields:**
  - `seq` increases by one per session with no gaps, and the desktop never reuses a number.
  - `started_at` is in server time.
  - `source` is one of `camera`, `third_eye`, `screen`, `native`, `editor`, `audio`, `interview`.
  - `details` holds the per-event metadata: §60's process fields, §62's focus fields, §63's device fields.
- **`200`:** `{ "acked_through": 41, "missing": [] }`.
- **Missing events:** the server records gaps as `TELEMETRY_GAP`, and the desktop resends what's listed in `missing`.
- **Duplicates** (a `seq` already stored) are ignored, so retries are safe.
- **Event names:**
  - camera: `FACE_ABSENT`, `MULTIPLE_FACES`, `FACE_TOO_FAR`, `FACE_TOO_CLOSE`, `GAZE_DEVIATION`, `CAMERA_OBSTRUCTED`, `PHONE_DETECTED`, `UNEXPECTED_PERSON_DETECTED`, `GAZE_CALIBRATED` and `GAZE_CALIBRATION_FAILED` (the eye check before Start, C8-16: `details` holds `reason` and the five readings as numbers; `reason` is `not_centred`, `corners_too_close`, `unavailable`, or since C8-42 `unclear` (a point not read after two tries; no readings sent) or `skipped` (the candidate skipped it; no readings sent));
  - devices: `CAMERA_DISCONNECTED`, `MIC_DISCONNECTED`, `SCREEN_CAPTURE_STOPPED`;
  - focus and processes: `APPLICATION_FOCUS_CHANGE`, `WINDOW_MINIMIZED`, `BLOCKED_PROCESS_DETECTED`, `PROCESS_INVENTORY`, `APPLICATION_OPENED`, `APPLICATION_CLOSED`, `EXTERNAL_DISPLAY_CHANGE`;
  - environment: `CAPTURE_EXCLUDED_WINDOW`, `UNEXPECTED_WINDOW`, `REMOTE_SESSION_DETECTED`, `VIRTUAL_DEVICE_DETECTED`, `VM_DETECTED`, `CLIENT_INTEGRITY_WARNING`;
  - audio: `ADDITIONAL_SPEAKER_DETECTED`;
  - lifecycle: `CAMERA_RECONNECTED`, `MIC_RECONNECTED`, `SESSION_INTERRUPTED`, `SESSION_RESUMED`;
  - editor: `EDITOR_PASTE`, `EDITOR_FOCUS_CHANGE` (§48's other editor events go through the coding contract).
  - raised only by the server's third-eye vision agent (C7-2, never accepted from a device): `SECONDARY_SCREEN_DETECTED`, `CANDIDATE_LEFT_VIEW`, `HANDS_OUT_OF_VIEW`, `UNUSUAL_MOVEMENT`, `THIRD_EYE_VIEW_CHANGED`. A camera or third-eye event the other camera also saw within the previous or next 10 s carries `details.server.corroborated_by` with the reason `both-cameras`; the later of the two events carries it (the earlier one is already recorded).
- **The eye check and looking away** (Q122, ADR-0112). A look away counts against nobody unless the eye check behind it was good; the server decides that itself, whatever the device says.
  - `GAZE_CALIBRATED`'s `details`: `corners` (`topLeft`, `topRight`, `bottomRight`, `bottomLeft`), `centre` and `taken_at` (ISO 8601, with a time zone). Each point is `{ "yaw", "pitch", "eyeX", "eyeY", "samples", "spread" }`: the reading, how many looks it is the middle of (2 or more), and how far they lay apart.
  - The server scores the check from 0 to 1 with the desktop's own formula; `gaze-calibration-cases.json` holds both to the same answers. It needs 0.5.
  - A `GAZE_DEVIATION` is acknowledged and **not stored** when: there was no eye check, it failed or was skipped, it scored under 0.5, it is older than 4 hours, a point has no `samples` or `spread` (an older app), the camera or a display changed after it, the session's policy doesn't check gaze, or the candidate has the `relaxed_gaze` accommodation. The report then says that eye movement was not measured, and why.
  - A stored one carries the check's score as `details.server.gaze_quality`.
  - **Taking one back:** the device sends the same episode once more (`event` and `started_at` unchanged, `phase` `ended`) with `details.unmeasured: true` when the candidate never looked at the screen again and so must have moved. The event stays in the log as information and stops counting everywhere. An earlier phase that arrives later doesn't bring it back.
  - `GAZE_CALIBRATION_FAILED` is information (INFO). It asks for no picture and raises no alert.
- **Phones** (Q121, ADR-0112): `PHONE_DETECTED` means that something in the picture looks like a phone. The detector is as sure of a calculator as of a phone, so a person looks at the picture before it means anything.
  - `details.sure` (the desktop) and `details.third_eye.sure` (the vision agent) say whether the camera was sure enough: `true` from a score of 0.65 held 3 s on the desktop, and 0.60 held 4 s on the phone camera. `false` is a **possible phone**: it is recorded from a lower score (0.50 and 0.40, held 2 s), stays INFO with the reason `capped:possible-phone`, asks for one picture, and never warns the candidate, however long it lasts.
  - The same episode may turn from `false` to `true` (the desktop sends `phase` `escalated`); it is then graded as any phone. It never turns back.
  - An older app sends no `sure`: its event is graded as a phone.
- **Windows that hide** (Q117, ADR-0111): `CAPTURE_EXCLUDED_WINDOW` is a window its program keeps out of screen recordings, also when the program has cloaked it. `UNEXPECTED_WINDOW` is one on top of all others that also lets clicks through or shows no taskbar button; the desktop doesn't send it for a window it has already reported as excluded from capture, or for one of Windows' own programs. It has no duration, so it is recorded as information.
  - `details` of both: `{ "pid", "process_name", "publisher" (from a valid signature only, else null), "window_title", "display_affinity": "none | monitor | exclude_from_capture", "topmost", "click_through", "no_taskbar", "self_cloaked", "width", "height" }`.
  - `no_taskbar` is what the window's own style says. A program that removes its button through the Windows shell instead shows no such style.
- **Known tools:** the session's `app_rules.blocked` also carries the rules of the published interview-assistance tools (category `ai_assistant`), from `hirevion_core/proctoring/known_tools.json`; the pinned policy records its version as `known_tools_version`. The platform's and the organisation's own rules come first, and a platform rule that is switched off stays off.
- **A match is a signal for a person to review, never proof.**
- **No key logging:** no event ever carries what a key typed.

## Heartbeat — `POST /proctoring/heartbeat` (PRD §90)

- **When:** every `heartbeat_seconds`.
- **Body:**

```json
{ "proctor_session_id": "uuid", "seq_high": 41, "camera": "on", "mic": "on", "screen": "capturing",
  "third_eye": "connected", "displays": 1, "cpu_percent": 31, "vision_fps": 9.5 }
```

- **`camera`, `mic`, `screen`:** `on` (`capturing` for the screen), `off` (`stopped`), or `starting` for up to 20 s while they open at the start (the server takes it as unknown, not as a disconnection).
- **`200`:** `{ "server_time": "…", "missing": [], "app_check": null }`.
- **`app_check`:** `null`, or about every ten minutes a number the app must sign and send to `POST /interviews/{id}/app-check` within two minutes ([interview-session.md](interview-session.md), "The app check"). An unanswered one is recorded; it never closes the session.
- **Missed heartbeats:** the server raises `TELEMETRY_GAP` and the related disconnection events itself, so a client that stops sending heartbeats can't hide.

## From a browser (Q132; ADR-0164)

A page sends what it can see: `APPLICATION_FOCUS_CHANGE` with `details.seen_by: "browser"` (the tab was hidden or lost the keyboard; what the person went to isn't known, and isn't guessed), the camera's events and the phone's. It never sends a process list, a window, an integrity warning or a hidden window, and the server doesn't expect them: no `no_process_list` for a browser.

The recruiter's `GET /proctoring/{interview_id}` says so in `browser`: `null` for the app, else `{ "not_checked": [...] }` with any of `running_apps`, `hidden_windows`, `app_integrity`, `remote_session`, `virtual_machine`, `virtual_devices`, `displays`, `whole_screen`. Show each as "not checked in a browser". It is never a pass and never a warning.

## Evidence snapshots — `POST /proctoring/evidence-uploads`

- **Body:** `{ "proctor_session_id": "uuid", "kind": "screen | camera", "seq": 41, "content_type": "image/jpeg", "bytes": 84213, "sha256": "…" }`.
- **`200`:** `{ "upload_url": "<write-only SAS, 5 minutes>", "blob_path": "…", "headers": { "x-ms-blob-type": "BlockBlob" } }`.
- **Linking:** the desktop PUTs the bytes, then references `blob_path` in the event's `evidence`.

## Changes

- 2026-12-23 (audit Q132; ADR-0164): added `browser` with `not_checked` to the recruiter's answer, and `details.seen_by: "browser"` on a focus change.
- 2026-12-23 (audit Q127; ADR-0115): the heartbeat's answer carries `app_check`. `CLIENT_INTEGRITY_WARNING` and `TELEMETRY_GAP` raised by the server carry `details.reason` when it compared the app's word with what arrived: `app_altered`, `app_replaced`; `app_unanswered`, `events_withheld`, `recording_repeats`, `no_process_list`, `display_not_recorded`. `CANDIDATE_LEFT_VIEW` carries `never_seen: true` when the phone camera never showed anybody. The recruiter's `GET /proctoring/{interview_id}` gains `app_check`.
- 2026-12-22 (audit Q121 and Q122; ADR-0112): the eye check's points carry `samples` and `spread`; a look away without a good, fresh eye check is acknowledged and not stored; `unmeasured` takes one back; a failed eye check is information. No route or field of the API's own schema changed.
- 2026-12-22 (audit Q117; ADR-0111): the desktop now sends `UNEXPECTED_WINDOW`; both window events say who published the program and how the window hides; the blocked rules include the known tools.
- 2026-10-09: drafted by lane B.
- 2026-10-09: reviewed by lane C; no field changes. Clarified: events and heartbeats after the interview completes answer `409 proctor-session-closed`; an unknown `event` or `source` is `422 unknown-event` (the whole batch is refused, so nothing is half-stored); a batch holds at most `batch_max_events`.
- 2026-10-11, SP-14 built (lane C), the desktop's proposals decided:
  - **(a) Accepted.** `POST /proctoring/session` always answers `acked_through` (0 for a new session): everything up to it has arrived, so a client that lost its queue continues after it.
  - **(b) Accepted.** An app rule may carry `with: [{match, value}]`; every condition must hold. A blocked `name` rule fires only through `with` (the catalogue and the database refuse a blocked name rule without one); an allowed `name` rule may stand alone. The answer lists the platform catalogue's rules, the organisation's own, and the allow rules an approved `assistive_technology` accommodation adds.
  - **(c) Accepted.** New event names `DEVICE_CHANGE` (a camera or microphone other than the one in use, §63) and `UNEXPECTED_WINDOW` (a topmost overlay, §62). Events only the server raises are not accepted from a device (`422 unknown-event`): `THIRD_EYE_DISCONNECTED`, `THIRD_EYE_RECONNECTED`, `TELEMETRY_GAP`.
  - **(d) Accepted.** `details` may hold `severity_hint` and `category` (the device suggests, the server decides: the server stores the hint as a note and takes the category from the rule at `rule_index` in the session's `app_rules.blocked`, else from `category` if the catalogue knows it); `ongoing` and `continued` on focus and minimise chunks; `matched_by`, `rule_index` and `already_running` on blocked processes; and from the face module `phase` (`started`, `escalated`, `ended`), `level`, `frames`, `max_faces`, `face_height`, `mean_luma`. Events that share `event` and `started_at` and carry a `phase` are one episode, stored as one event updated in place (a later phase wins; an older one arriving late never undoes it; its severity never goes down). Keys that could carry typed or pasted text (`keys`, `keystrokes`, `text`, `clipboard`, ...) are dropped, and `details` is bounded (strings 300 characters, 8 KB in all).
  - **(e) Accepted.** A `signature` rule matches the SHA-256 (hex) of the signer certificate.
  - **(f) Accepted.** The first heartbeat should arrive as soon as the uploader starts. The server counts a heartbeat gap from the last heartbeat, or from the session's opening when there has been none, and raises `TELEMETRY_GAP` after `heartbeat_seconds` x 4 (20 s) of silence.
  - **`missing` is a flat list of sequence numbers**, lowest first, at most 500, in the events and the heartbeat answers (the heartbeat adds what `seq_high` says the device made and the server hasn't got). Numbers still missing 30 s after they were first noticed are recorded once as a server `TELEMETRY_GAP` (retries and batches that arrive out of order fill them sooner and raise nothing). `started_at` must carry a time zone (`422` otherwise).
  - **Bounds:** a `seq` below 1 or more than 100 000 ahead of the highest received is `422 seq-out-of-range`; a batch over `batch_max_events` is `422 batch-too-large`.
  - **After the interview ends**, events are still accepted for 10 minutes so the desktop can drain its queue; heartbeats and evidence slots for a closed session are `409 proctor-session-closed` at once, and so is everything after the 10 minutes.
  - **Level `off`:** the session opens with no checks; events are acknowledged and not stored.
  - **Snapshots on request.** When a CRITICAL event is raised the server asks for a screen picture (and a camera one where the camera matters). The heartbeat answer gains `snapshot_requests: [{request_id, event_id, kind: "screen | camera", requested_at}]`; a request expires after two minutes. The desktop answers with `POST /proctoring/evidence-uploads` carrying `request_id` (the `kind` must match and `seq` is not needed), takes the same write-only URL as for any snapshot, and PUTs the picture; the blob is already linked to the event. Asking again with the same hash gives the same blob; a different hash is `409 evidence-locked`; an unknown or foreign `request_id` is `404 snapshot-request-not-found`. A snapshot the device takes by itself still needs `seq` and is named in the event's `evidence`.
- 2026-11-21, C8-6 (ADR-0046): `PROCESS_INVENTORY` (INFO, check `processes`) is sent once when monitoring starts. Its `details` are `{ "count": n, "processes": [ { "name", "path", "publisher", "window_titles" } ] }`. The server keeps up to 2,000 processes whole as the event's `process_metadata` evidence (each with those four fields only, strings at most 300 characters, at most 5 window titles). The event's details keep `count` and `windows`, the names of the processes with a window.
- 2026-12-06, C8-27 (ADR-0084): `APPLICATION_OPENED` and `APPLICATION_CLOSED` (INFO, check `processes`) follow each app with a visible window outside the interview's own processes.
  - **`APPLICATION_OPENED`** is sent when such an app starts during the interview, or when an app already running shows its first window. Its `details` are `{ "pid", "name", "publisher" (from a valid signature only, else null), "start_time", "already_running" }`.
  - **`APPLICATION_CLOSED`** is sent when an app that had a window exits, including one open at the start. Its `details` are `{ "pid", "name", "already_running" }`.
- 2026-12-07, C8-29 (ADR-0088): the same two events follow background apps (no window, an executable outside the Windows directory, not the interview's own), by name, with `"background": true` in `details`.
  - **`APPLICATION_OPENED`** once such an app, started during the interview, has run for 5 s: `{ "pid", "name", "publisher", "start_time", "already_running": false, "background": true }`, at the time it started. Apps running at the start are in the inventory instead.
  - **`APPLICATION_CLOSED`** a minute after its last process exits (sooner when the interview ends), at the time of that exit: `{ "name", "already_running", "background": true }`. A process of the same app returning within the minute cancels it.
  - The start inventory's entries carry `"interview_app": true` for the interview's own processes.
  - **Privacy:** neither event carries window titles or the path.
  - **Use:** the server keeps both as records for the recruiter's list of background apps, never as findings.
- 2026-12-30: no change to the calls. The desktop's side of the end is written down: `409 proctor-session-closed` on a heartbeat ends the heartbeats only, and the queue is still sent, since the events added last say how long what was going on had lasted. Until now the app and the browser version took it as the end of both, and an absence that lasted to the end stayed open with the length of its first report.
