# C8-15 Honest checks: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The interview screen warns only about real failures, says which part failed, and clears the warning when the part recovers. The reason for every problem reaches the app's log.

**Architecture:**
- A pure `FrameHealth` decides when the face module has failed (5 failed frames in a row, or 15 s without an analysed frame) and when it has recovered.
- `FaceModule` reports `onError` only at that point and `onRecovered` when frames are analysed again.
- `InterviewServices` keeps each problem's reason, logs it through a new `service_problem` Rust command, restarts only the face module when it fails, and tells the screen when a part recovers.
- `health.ts` separates face tracking from the camera, and maps the phone's states to matching words.

**Tech stack:** TypeScript (Vitest, node), Rust (Tauri 2 command, `cargo test`), the desktop e2e.

**Spec:** `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md`, section C8-15.

## Global Constraints

- **Tests:** TDD; run only the touched suites (`pnpm exec vitest run <files>`, `cargo test -q -p hirevion-desktop`, the desktop e2e); biome, tsc and clippy clean.
- **Logging:** logged text is scrubbed with `crash::scrub_text` and capped at 300 characters. No personal data, tokens or paths.
- **Strings:** every string goes in both `en-US.json` and `en-IN.json`.
- **Commits:** as Devaraj-05, no attribution, never `--no-verify`.

## Root cause (recorded before changing behaviour)

`FaceModule.tick` calls `onError` for any single frame the worker doesn't answer within 2 s, and for any failed grab. `InterviewServices` turns that into `problem("vision")`, which sets the screen's problem set. Mid-interview nothing ever clears it: `retryLater` runs only inside `ensure`, and `onReady` only fires there. So one slow frame put "Needs attention" on the main camera and showed the services notice for the rest of the interview, while face tracking kept working.

Two facts point to a stall of the webview at 15:49:
- The run's `TELEMETRY_GAP` (46 s) and `APPLICATION_FOCUS_CHANGE` (6.5 s) are its only events from 15:49.
- The owner's screenshot was taken at 8:19 elapsed, which is 15:49:34.

The reason itself was never logged; from this part on it is.

The side camera showed "Connecting to your phone" with "Needs attention" because the interview had no phone paired (`not_paired`): `indicators` called that a problem, and the note fell through to "connecting".

## Tasks

### Task 1: `FrameHealth` (`src/vision/frame-health.ts`, test `frame-health.test.ts`)
- **Tests:**
  - 4 failures don't fail it, the 5th does, once;
  - 15 s without an analysed frame fails it;
  - a good frame resets the count;
  - `ok()` reports a recovery once;
  - no failure is reported twice in a row.
- **Implement:**
  - `FAILURES_IN_A_ROW = 5`, `SILENT_MS = 15_000`;
  - `failed(now): boolean` (true when it has just become failed);
  - `check(now): boolean` (silence);
  - `ok(now): boolean` (true when it has just recovered).

### Task 2: The face module uses it (`src/vision/face-module.ts`, `face-module.test.ts`)
- **Tests:**
  - one unanswered frame no longer calls `onError`;
  - five in a row do, once, with the reason;
  - an analysed frame after that calls `onRecovered`.
  
  Update the existing "frees a frame the worker never answers" test: it keeps checking that the frame is freed, and expects the error only after the fifth.
- **Implement:**
  - `health` is created in `begin()`;
  - a busy timeout, a failed grab, or a worker `error` message after ready go through `trouble(reason)`;
  - `tick` also runs `health.check`;
  - `onResult` calls `onRecovered` when `health.ok` says so;
  - a crashed worker (`worker.onerror`) still reports at once;
  - new option `onRecovered`.

### Task 3: Services keep the reason, restart only the face module, report recovery (`src/interview/services.ts`, `services.test.ts`, `native-services.ts`, `screens/interview.tsx`)
- **Tests:**
  - a problem's reason goes to `deps.logProblem(part, reason)`; Rust's problems go there with their code;
  - a face failure mid-interview reports `vision` and schedules a face restart, not `servicesStart`; the restart stops the old module and starts a new one, then reports `onRecovered("vision")`;
  - a module that recovers by itself cancels the restart and reports `onRecovered("vision")`;
  - restarts give up after `maxRetries`.
- **Implement:**
  - `ServicesDeps.logProblem`;
  - `ServicesOptions.onRecovered`;
  - `FaceStartOptions.onRecovered`;
  - the policy kept from `ensure` for restarts.
  
  `interview.tsx` deletes the recovered part from its problem set.

### Task 4: Indicators and words (`src/interview/health.ts`, `health.test.ts`, `screens/interview-stage.tsx`, `screens/interview/top-bar.tsx`, `screens/interview.tsx`, i18n)
- **Tests:**
  - `indicators` adds `face` (from `vision`); `camera` follows `recording` only;
  - `not_paired` gives a null phone, shown as "Not connected";
  - `phoneNote(phone)` gives `connecting` / `lost` / `noPicture` / `notPaired`;
  - `noticeKey(problems)` gives null, `faceProblem` (only vision) or `servicesProblem`.
- **Implement:**
  - a `face` status item (lucide `ScanFace`) in the top bar;
  - the notice from `noticeKey`;
  - the side note from `phoneNote`.
- **New strings:**
  - `health.face` "Face tracking";
  - `faceProblem` "Face tracking stopped. Please keep this window open; the app is restarting it.";
  - `cameras.side.notPaired` "No phone is connected for this interview.";
  - `cameras.side.lost` "Your phone isn't connected. Open the interview page on your phone again."

### Task 5: The `service_problem` command (Rust: `src/crash.rs`, `src/lib.rs` in both handler lists; TS `src/native/commands.ts`)
- **Test (`cargo test`):** `problem_line("vision", reason)` gives `services: vision: <scrubbed reason>`, capped at 300 characters, with an email redacted.
- **Implement:** `#[tauri::command] pub fn service_problem(part: String, reason: String)`, which `eprintln!`s the line and adds a Sentry breadcrumb (category `services`). Bind it as `commands.serviceProblem` and use it in `nativeDeps.logProblem`.

### Task 6: Records and landing
- ADR-0072: context, root cause, decision, consequences.
  - **Not done, and why:** dropping uploads answered `404 interview-not-found`. That answer also comes when another candidate signs in on the same computer, so deleting would lose the first candidate's recordings.
- Update STATUS and PENDING item 15; commit, push, fast-forward main.
- **Live check** in the owner's next spoken run:
  - no services notice without a real failure;
  - the desktop log names any problem's reason;
  - the side tile says "Not connected" when no phone was paired.
