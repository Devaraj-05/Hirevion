# ADR-0103: Chaos drills on the real desktop app, and what they changed

- **Status:** Accepted (B5)
- **Date:** 2026-12-22
- **Request:** MASTER §16 "Chaos drills" (PRD §95), PENDING_TASKS B5.
- **Plan:** `docs/superpowers/plans/2026-12-18-b5-chaos-drills.md`. **Results:** `docs/drills/2026-12-b5.md`.

## Context

The uploader, the event queue and the conductor each had outage tests of their own. Nothing ran the real app through a fault against the real stack, from sign-in to the recording in storage.

## Decision

### The drills

- **`pnpm --filter @hirevion/ai-interviewer-desktop drills`** runs the debug app under `tauri-driver` against an API of its own on port 8000 (LiveKit's webhooks go there), one fresh interview per fault: `kill`, `drop` (5 minutes), `stall`, `fail-uploads`, `unplug-camera`, `unplug-mic`.
- **Network faults** come from a small proxy in front of the API and blob storage (`e2e/drills/proxy.mjs`). LiveKit isn't proxied: the webview's content security policy allows only its real address, and we don't loosen that for a test.
- **Unplugging** is `HV_CHAOS_UNPLUG=<device>:<after>:<for>`, which feeds the monitor's own "device changed" observation. Debug builds only.
- **Answers** go through a debug-only hook (`window.hvTestAnswer`), because candidates have no box to type in.
- **A drill passes** (`e2e/drills/judge.mjs`) when the interview ended, an answer came after the fault, every track is acknowledged and reaches from start to end with no hole the fault doesn't explain, each expected event came once, and no other loss was reported.

### Test runs never open the real camera or microphone

`msedgedriver` replaces the variable that carried WebView2's fake-device switches, so earlier runs could open the computer's own devices. Debug builds now take `HV_DESKTOP_FAKE_MEDIA=1`, and every run checks the browser's command line and stops before any access if the switch isn't there.

### What the drills and the voice check found, and the fixes

| Found | Fix |
|---|---|
| A device or screen that took seconds to start was "disconnected" | The heartbeat says `starting` for up to 20 s |
| Each heartbeat put off the server's watcher, so a disconnection that recovered stayed open to the end, as CRITICAL | A heartbeat never delays a look an open event waits for; a recovered event ends when it recovered |
| After a rejoin the app numbered segments from 0 again, and what it recorded was refused | Numbering goes on after what the PC and the server hold |
| After a restart two uploaders worked on one interview and both stopped | One per interview; the leftover one ends first |
| Recording and monitoring gave up after five tries to start | They are retried for the whole interview |
| The screen was recorded for up to a minute after the end | The screen recorder stops first |
| "Close app" ended the upload, and an ended interview's leftovers were refused for good | The window hides and the app stays until the upload is done (15 minutes at most); the laptop that took the interview may upload for 7 days |
| Words spoken over a question that was cut off counted as its answer | They go with the answer before, and the question is asked again |

### Answers are only spoken (owner, 2026-12-22)

The typed-answer box is gone from the interview, and "Answer in writing" from the accommodations a candidate can ask for in the app and the portal. A failed voice connection is retried every 10 seconds, or at once with **Try again**. The server's text mode stays for the simulator and the tests.

### Installers

`pnpm check-installer` checks what `bundle` built: the app's architecture, Authenticode, the updater's signature against the public key in `tauri.conf.json`, a silent per-user install and a complete uninstall, and on a PC of the same architecture the launch. ARM64 builds also need the clang component of the C++ build tools.

## Consequences

- The drills need the local stack, port 8000 and about 40 minutes, and the app's window must be left alone.
- They record the real screen into the local stack's storage.
- An outage of over two minutes that also takes LiveKit away still ends the interview (one reconnect within two minutes, C8-9); what was recorded is kept.
- **An accessibility gap, by the owner's decision:** a candidate who can't speak has no way to answer in the app. A recruiter has to arrange another way.

## Not covered

- Killing the interview agent (lane C's simulator does it), restarting LiveKit, and disconnecting a real phone.
- Physically unplugging a device, and running the ARM64 app on an ARM64 PC.
