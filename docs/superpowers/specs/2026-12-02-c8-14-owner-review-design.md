# C8-14 to C8-17: the owner's review of 2026-12-02 — design

The product owner took a spoken interview on the desktop app on 2026-12-02 (interview
`01a2369b-…`, a 45-minute voice interview with a coding question) and reported seven problems.
This design answers them in four parts, built in this order, one per session.

## What the run showed

| # | Owner's report | Cause found |
|---|---|---|
| 1 | The coding panel is on screen all the time | The three-column screen (ADR-0052) keeps the left column with a "Coding question will appear here" placeholder. |
| 2 | A doubt asked during coding ended the coding round | `Orchestrator.answer` (`engine/orchestrator.py:183`) has no coding branch: anything said while a coding question is open is analysed as its answer, the question closes and the interview moves on. In the run the coding question closed after 2 of its 10 minutes with the code half-written (`coding_submissions.source = closed`). |
| 3 | The transcript scrolls; the owner wants subtitles | The centre column shows the full live transcript (ADR-0052). |
| 4 | "Some of the checks that protect your interview didn't start" | The face-tracking part (`vision`), not the camera or the recording: the microphone and screen indicators stayed green. `FaceModule.tick` reports an error when one frame takes over 2 s (`BUSY_TIMEOUT_MS`) or one grab fails; `InterviewServices` turns every such error into a problem and a services restart, and drops the reason (`onError: () => this.problem("vision")`), so nothing logs why. The unoptimised debug build is the likely trigger; the reason is captured first (below). |
| 5, 6 | Don't list background apps; refuse to start while they run | The close-apps check (ADR-0046) lists blocked, background and open apps by name and lets the candidate continue past background and open apps. |
| 7 | Both cameras showed "Needs attention" | Main camera: the same face-tracking error (`health.ts` maps `vision` onto the camera). Side camera: no phone was paired in the run, so that state was right. |
| — | "Could you clarify what is easy 11?" got "Please keep to the interview's rules" | A clarification request was treated as manipulation. |

The run's question plan and evaluation came from the `mock` AI: eight orphaned API processes from
the D7-2 load test (`HV_AI_PROFILE=mock`) were still consuming the plan and evaluation streams.
They were stopped on 2026-12-02. This was an environment fault, not a product bug. Live checks start by confirming that no
stray `uvicorn` processes are connected to Postgres or Valkey.

## C8-14 The interview screen: coding mode and subtitles (points 1–3)

**Layout:**
- Two columns by default: the AI (orb, state and subtitles) and the cameras.
- When a coding question (`workspace: "code"`) opens, the coding panel takes the AI column's place, and the cameras stay. The panel shows the question, its instructions, the language, the editor, Submit, and the question's own countdown. Its header says "The interviewer is waiting. Press Submit when you're done."
- A design question (`"whiteboard"`) is answered by voice, so its notes pad sits beside the AI column and the AI keeps listening (amended while planning, 2026-12-02).
- After Submit or time-up the AI column returns.
- Every breakpoint keeps the top bar (timer and End Interview).

**The AI during coding:**
- It reads the coding intro and the question once, then stops listening until the question closes.
- **Agent:** when the open question is a coding question, the agent turns its audio input off (`session.input.set_audio_enabled(False)`) after the question is spoken, and back on when the next question opens. Nothing said in between reaches the engine, and the agent never replies.
- **Engine (the safety net):** `Orchestrator.answer` on an open coding question records nothing, closes nothing and returns an empty turn. Only `submit_code` or the clock closes it. A test proves speech can't close a coding question.
- **Ending the question:**
  - Submit → `submit_code` → "Thanks, I've got your code" → the next stage.
  - Time-up → the tick closes it, and the latest draft is stored as today (`source = closed`).
  - End Interview works throughout.
- The candidate subtitle row is hidden during coding.

**Subtitles (no scrolling, no history):**
- Two caption rows under the orb, at most two lines each, holding only the latest words. Older words roll off the top; there's no scroll bar.
- **AI row:** the sentence being spoken, in step with the voice (`lk.transcription` segments). It stays until the AI speaks again, so the question can be re-read while answering.
- **You row:** the candidate's current utterance; interim words are lighter and replaced by the final text. It clears when the AI starts its next turn.
- The `transcript.ts` store stays. The view changes, and a `subtitles(store)` selector returns the two rows.
- A polite live region announces final AI lines only.

**Clarification requests:**
- The deterministic classifier gains a `clarify` intent ("what do you mean", "can you clarify", "what is <word from the question>", "can you explain the question"). The AI repeats the question once, with a short lead-in ("Sure — here it is again: …").
- The analysis prompt's manipulation rule excludes questions about the question itself.
- "Can you tell me the answer?" stays manipulation.
- Coding mode doesn't need this, because the AI isn't listening then.

**Tests:**
- **Engine (pytest):** speech can't close a coding question; `submit_code` and time-up do; the clarify intent and the manipulation boundary.
- **Agent:** audio input off and on around coding questions.
- **Desktop (Vitest):** `subtitles()` rows (interim → final, roll-off, clearing on the AI's next turn); the layout mode from the open question's workspace.
- **Desktop e2e (Rust stub):** the general question shows two columns and no coding panel; the coding question shows the panel without the orb column; Submit brings the AI back.

**ADR-0071** supersedes ADR-0052's always-on left column and scrolling transcript.

## C8-15 Honest checks (points 4 and 7a)

- **Reason first:**
  - `InterviewServices.problem(part, reason)` keeps the reason and writes it to the app log (part, code, message) through a small Rust `log_warning` command, so the desktop log shows why.
  - Rust's `services_start` problems are logged the same way.
  - Before changing behaviour, run the debug build once and record the real reason.
- **Hiccups aren't failures:**
  - A slow frame or a failed grab skips that frame.
  - The face module reports `vision` only after 5 consecutive failures, or no processed frame for 15 s. Either one restarts the face module itself, not all the services.
  - A recovered module clears its problem.
- **Indicators:**
  - The main camera tile shows "Needs attention" only when the camera track has ended or is missing, or the camera recording failed.
  - A face-tracking failure shows as its own status-strip item ("Face tracking") and keeps the services notice, reworded: "Face tracking stopped. Please keep this window open; the app is restarting it."
  - The side camera keeps its states. Its note when the phone isn't connected says what to do ("Open the link on your phone again").
- **Leftover uploads:** a recording upload answered `404 interview-not-found` (an interview that no longer exists) is dropped instead of retried at every launch.
- **Tests:**
  - Vitest: the consecutive-failure rule, problem and recovery, and reason logging.
  - Rust: the 404 drop, with `cargo test`.
  - A live run on the debug build shows no false notice for the whole interview.
- **ADR-0072.**

## C8-16 Eye check and look-away warning (point 7)

**The eye check:**
- It is the last preparation step, after the computer and apps checks and before Start. The clock isn't running yet.
- It runs full screen, in the same geometry as the interview screen.
- Five numbered targets appear one at a time: 1 top-left, 2 top-right, 3 bottom-right, 4 bottom-left, 5 centre. Each is a 56 px circle, 32 px from the edges.
- The instruction: "Look at the number and click it."

**Capturing each click perfectly:**
- A click counts only when the face landmarker gives one face with a valid gaze reading in the window from 200 ms before to 300 ms after the click. The reading is the median over that window: head yaw, pitch, and eye x and y (`vision/gaze.ts` readings).
- If there's no valid reading (no face, two faces, eyes closed), the click doesn't count. The same target stays, with "We couldn't see your face clearly — keep your face in view and click 1". This guarantees five clean captures; it is not a retry of the judgement.

**Judging the centre once, no retries:**
- The four corner readings span the candidate's on-screen area.
- The centre reading passes when it lies in the middle half of that span on both axes (normalised position 0.25–0.75, horizontally and vertically) with one face in view.
- The check is **unreliable** when the corners are too close together (a span under the minimum: the candidate didn't look at the corners).
- Verdict: `passed`, or `failed` with reason `not_centred` or `corners_too_close`. The interview starts either way. A failed check is flagged for the recruiter: "Eye check failed: not looking at the centre of the screen", on the interview's proctoring report and integrity summary.

**Storage:**
- Numbers only (five readings and the verdict), never pictures.
- Sent as a proctoring event `gaze_calibration` once the proctoring session opens. It is an information event when passed and a warning when failed; the server's rules give its weight.
- It is also kept locally for the interview, so a reconnect (C8-9) reuses it.

**Gaze during the interview:**
- With a passed check, "looking at the screen" means inside the corners' span plus a small margin, judged against the centre reading. This replaces the first-readings resting pose and the default rules.
- Without a passed check, gaze falls back to today's resting-pose method.

**Look-away warning to the candidate:**
- After 3 s away (or 3 s with no face), a non-blocking notice: "Please keep looking at the screen." (or "We can't see your face — please stay in view of the camera.").
- It hides when the candidate looks back, and is shown at most once every 30 s.
- The server's rules are unchanged: a warning event after 10 s, never critical on its own (PRD §57).

**Tests:**
- Vitest:
  - the click-capture window and median;
  - the centre judgement (inside, outside, too-close corners);
  - gaze bounds from a calibration;
  - the look-away notice timing (3 s, at most once every 30 s).
- Server: the `gaze_calibration` event accepted and shown on the report.
- e2e on the stub: the five targets in order.

**ADR-0073.**

## C8-17 Background apps (points 5 and 6; the owner tests it at the end of the build)

- **No list:**
  - The check shows one message, "Close all background apps before you start, then press Check again", with Check again. App names aren't shown to the candidate.
  - The recruiter still gets the startup integrity report as today.
- **What counts:** everything the check finds today:
  - blocked apps from the policy's catalog;
  - background apps the catalog flags;
  - open windowed apps that aren't on the allowed list.
  
  System processes and the interview app stay excluded.
- **Start refused while any run:**
  - The verdict's "advise" becomes "close", so there's no Continue.
  - The Rust start command scans again and refuses with `apps-open` if anything is still running, so it isn't only the screen. The app returns to the check.
  - The C8-9 reconnect screen applies the same rule.
- **A failed scan:** one automatic rescan. If it fails again, the start is allowed and flagged for the recruiter: a scan failure isn't evidence of open apps.
- **Test-build switch:**
  - In debug builds only (`cfg(debug_assertions)`), `HV_DESKTOP_ALLOW_OPEN_APPS=1` shows the warning with "Continue anyway (test build)", so the owner can keep testing with VS Code and Docker open.
  - Release builds always enforce.
- **Tests:**
  - Vitest: the verdicts, and that no names are rendered.
  - Rust: `cargo test` covers the start refusal and the debug-only switch.
  - Owner's live check: at the end of the build, as asked.
- **ADR-0074.**

## Order, tracking and verification

- **Tracking:** `PENDING_TASKS.md` C8 gets items 14–17 ("the owner's review of 2026-12-02"). Each part has its plan in `docs/superpowers/plans/2026-12-02-c8-<n>-….md`.
- **Each part:**
  - failing tests first, then only the touched suites (pytest, Vitest, `cargo test`, the desktop e2e);
  - its ADR;
  - STATUS and PENDING_TASKS updates;
  - a commit as Devaraj-05 without attribution, the branch pushed and main fast-forwarded.
  
  No code review (owner, 2026-12-02).
- **Live check:**
  - Confirm no stray API processes first.
  - C8-14 and C8-15: one spoken run on the debug build. Coding mode holds while the candidate talks; subtitles, not a transcript; no false notice.
  - C8-16: the eye check in the same run.
  - C8-17: last, without the test switch.
