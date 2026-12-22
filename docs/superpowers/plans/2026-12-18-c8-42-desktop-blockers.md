# C8-42 Implementation Plan: the candidate always gets through, and a question-first stage

- **Design:** `docs/superpowers/specs/2026-12-18-c8-42-desktop-blockers-design.md`. The owner approved it on 2026-12-18, choosing layout A: the question leads the interviewer card.
- **Execution:** inline, one task at a time, with no subagents (owner, 2026-12-22).
- **Branch:** `feat/c8-42-desktop-blockers`, rebased on `origin/main` d683e66.

**Goal:** no candidate is stranded before Start, and the question being answered is always readable in full.

**Architecture:**
- Logic goes in pure `.ts` modules with vitest tests. The desktop app has no component test library, so components stay thin over that logic.
- No Rust or API contract changes. The apps data (`AppsToClose`) and the question (`state.question`) already reach the webview.
- The one server change is the recruiter's label for `GAZE_CALIBRATION_FAILED`.

**Tech stack:** Tauri v2, React 19, Tailwind 4, use-intl and vitest (`ai-interviewer-desktop`), plus Python for one label.

## Global constraints

- **Test first:** write the failing test, run it, implement, run it green.
- **Desktop tests:** `cd ai-interviewer-desktop && pnpm exec vitest run <files>`.
- **Typecheck:** `pnpm run typecheck`.
- **Format:** `pnpm exec biome check --write <files>` from the worktree root.
- **Python:** `uv run pytest -x -q <file>`, with uv at its WinGet path.
- **Never run** `scripts/ci-local.sh`, `tauri dev` or the desktop e2e. Those belong to the final gate.
- **Every new string** goes in both `src/i18n/en-US.json` and `src/i18n/en-IN.json`. `i18n.test.ts` enforces this.
- **DESIGN.md's Named Rules apply:**
  - status colour always comes with a word;
  - no gradient on a button;
  - no tracked capitals outside the wordmark and watermark;
  - no text below 12 px;
  - WCAG 2.2 AA;
  - every new control is reachable by keyboard and named for screen readers.
- **Commits:** as `Devaraj-05 <padma.devaraj1800@gmail.com>`, with hooks on and no AI attribution. Messages look like `feat(desktop): … (C8-42)`.

## Checklist

- [x] **1. The apps gate names every app holding Start.**
  - `src/checks/app-list.ts`: `displayName`, `appList` (open windows = blocked + open, merged; background) and `supportContact`, with tests.
  - `src/checks/use-apps-recheck.ts`: every 4 s and on window focus.
  - `src/screens/prepare/apps-panel.tsx`, wired into `checks-step.tsx`, `reconnect.tsx` (re-check, then rejoin by itself once clear) and `prepare.tsx` (the `apps-open` refusal).
  - `App.tsx` passes the support contact down.
  - Copy in both locales; `e2e/desktop.e2e.mjs` now expects the names.
- [x] **2. The eye check always finishes.**
  - `src/prepare/eye-points.ts`, a state machine with tests: two misses accept a point; `skip`; the verdict.
  - Overlay: an always-visible Skip, Esc leaves, muted miss copy.
  - `steps()` gains an `eyes` flag; Prepare drops the step for approved `relaxed_gaze` or `assistive_technology`.
  - The `EyeCheck.reason` union gains `unclear` and `skipped`.
  - Copy; the backend label "Eye check failed or skipped" and its test; the proctoring contract.
- [x] **3. The question-first stage.**
  - `src/interview/question.ts` (question label logic, with tests) and `question-card.tsx`.
  - `src/interview/notices.ts` (order and cap of two, with tests) and `stage-notices.tsx`, in every layout.
  - A compact interviewer bar while coding.
  - Captions with "Interviewer" and "You".
  - An 88 px orb beside the state pill.
  - Text mode without voice decoration.
  - A camera column of `clamp(240px, 26vw, 340px)`, and the 800×600 fixes.
  - Gallery looks with questions.
- [x] **4. Problems in words.**
  - `src/interview/status-chip.ts`: the worst item and "+n more", with tests.
  - `top-bar.tsx` shows the chip.
  - `ResultLine` shows Passed, Needs attention or Failed.
- [x] **5. Buttons and type follow DESIGN.md.**
  - `PillButton` is solid Interviewer Blue outside the stage and ink on the stage.
  - End interview is `#c62828`, with the label "End interview".
  - No tracked capitals and nothing below 12 px.
- [x] **6. Visual check.**
  - Gallery states at 1280×800, 800×600 and in dark.
  - The mocked flow's apps panel and eye check.
  - Fix what one look shows, then look once more.
- [x] **7. Documents.**
  - ADR-0103 and the ADR index.
  - The desktop DESIGN.md, including The Question Holds Still Rule.
  - `docs/api/contracts/proctoring.md`.
  - `PENDING_TASKS.md`: C8-42 done, C8-43 open.
  - `docs/STATUS.md`.
- [x] **8. Finish.**
  - Typecheck, biome, the changed tests and the Python label test.
  - Commit, push the branch, fast-forward `main` and push it.

## What changed while building

- **The microphone chip's words.** The design's "the interviewer may not hear you" would have been false: that icon follows the recording. The chip says "Recording problem" (ADR-0103, decision 5).
- **The question's size** follows its length, and it sits a little above the middle of its space, so a short one leads and a long one fits.
- **An unread or skipped eye check** sends no readings: the event's corners need all four.
- **Also fixed:** a failed typed answer was silent in text mode; a skipped phone said "in place"; the code box's Submit was below the fold; the gallery drew its own console.
- **Checked by a sweep** of 64 screens and a walk through the steps before the interview (STATUS has the numbers), not by the desktop e2e.
