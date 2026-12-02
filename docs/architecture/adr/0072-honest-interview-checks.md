# ADR-0072: Honest checks on the interview screen

- **Status:** Accepted (C8-15)
- **Date:** 2026-12-02
- **Sub-project:** C8-15 (the owner's review of 2026-12-02, part 2 of 4)
- **Request:** the product owner, 2026-12-02:
  - on "Some of the checks that protect your interview didn't start": "why they didn't start is it actually error throwing correctly or not";
  - "why main camera and third eye poping needs attention".
- **Design:** `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md`.
- **Plan:** `docs/superpowers/plans/2026-12-02-c8-15-honest-checks.md`.

## Context

- **What the run showed:**
  - The microphone and screen indicators stayed green, so the failing part was `vision`, the on-device face module. `health.ts` mapped it onto the main camera, which was working.
  - The side camera said "Connecting to your phone" with "Needs attention": no phone was paired (`not_paired`), which `indicators` counted as a problem and whose note fell through to "connecting".
- **Why it stuck:**
  - `FaceModule.tick` called `onError` for any single frame the worker didn't answer within 2 s, and for any failed grab.
  - `InterviewServices` turned that into `problem("vision")`. Mid-interview nothing cleared it: retries run only inside `ensure`, and so does `onReady`.
  - So one slow frame showed the notice and flagged the camera for the rest of the interview, while face tracking kept working.
- **The likely trigger:** a stall of the webview. The run's only events around the screenshot (15:49:34) are a 46 s `TELEMETRY_GAP` and a 6.5 s `APPLICATION_FOCUS_CHANGE`.
- **Nothing logged the reason:** `onError: () => this.problem("vision")` dropped it.

## Decision

1. **A failure is a pattern, not a frame.**
   - `FrameHealth` says the face module has failed after 5 failed frames in a row (unanswered within 2 s, not grabbed, or the worker's error), or 15 s without an analysed frame.
   - It says the module has recovered when a frame is analysed again.
   - `FaceModule` calls `onError` once at that point and `onRecovered` on the way back. A crashed worker still reports at once.
2. **Only the broken part restarts.**
   - A face failure mid-interview restarts the face module alone, after the retry delay and at most 5 times. Rust's services and the recording go on.
   - A module that comes back by itself cancels the restart.
   - Recovery removes the part from the screen's problem set (`onRecovered`).
3. **Every problem says why.**
   - `InterviewServices.problem(part, reason)` passes the reason to `logProblem`.
   - That is the new `service_problem` command: one scrubbed line of at most 300 characters (`services: vision: …`) to the app's log, and a GlitchTip breadcrumb when crash reporting is on.
   - Rust's start problems go there with their codes, all of them (only the first was used before).
4. **The indicators say what is true.**
   - Face tracking is its own status item (a scan-face icon). The main camera follows the camera recording only.
   - The notice names face tracking when it is the only part down: "Face tracking stopped. Please keep this window open; the app is restarting it."
   - Otherwise the notice keeps the general words. It disappears when the parts recover.
   - With no phone paired, the side tile says "Not connected" and "No phone is connected for this interview."; a lost phone says "Open the interview page on your phone again".

## Not done

- **Dropping recording uploads answered `404 interview-not-found` (in the design):** not done. That answer also comes when another candidate signs in on the same computer, because their token can't see the first interview. Deleting would lose the first candidate's unsent recordings. The few refused uploads at launch stay; they cost nothing.

## Consequences

- A short stall (an overlay, a focus change, a busy GPU) no longer shows a warning. A real failure still does, now within 10–15 s, with its reason in the log, and the warning clears when face tracking works again.
- The face module's events pause while it restarts. The server's own rules (face missing and the others) still apply to what the restarted module reports.
- The reason in the owner's run stays unknown; the next spoken run's log will name any failure.
