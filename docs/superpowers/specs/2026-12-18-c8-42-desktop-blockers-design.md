# C8-42: the candidate always gets through, and the stage is question-first (design)

- **Date:** 2026-12-18.
- **Source:** the 2026-12-18 UI/UX review of `origin/main` @ 4210f11. The review is the untracked `docs/reviews/2026-12-18-ui-ux-review.md` in the main checkout. The desktop app scored 21/40 there and had three P0s.
- **Owner decisions (2026-12-18):**
  1. Fix the desktop blockers first.
  2. The apps gate names every app that holds Start, and Start keeps blocking.
  3. The interview stage goes question-first, then DESIGN.md is rewritten to describe what ships.

## Goal

A candidate can never be stranded before Start, and can always read the whole question they're answering:
- every app that holds Start is named, with how to quit it;
- the eye check always finishes;
- the current question stays on screen in full;
- whatever the app needs to tell the candidate stays visible in every layout, coding included, and says its problems in words.

## Scope

### In C8-42

| # | Change | Review item |
|---|---|---|
| 1 | Apps gate: name every app holding Start, with how to quit it; re-check automatically; give the support contact | D1 (P0) |
| 2 | Eye check: a visible Skip; a point is accepted after two misses; skipped for approved accommodations; calm copy | D2 (P0) |
| 3 | Question-first stage: the current question pinned in full; live captions separate; a smaller orb | D3 (P0) |
| 4 | Stage notices in every layout; a compact interviewer bar while coding | D4 (P1) |
| 5 | Problems in words: a top-bar problem chip, and pass/fail words on every system-check row | D5 (P1) |
| 6 | Buttons and type per DESIGN.md's own rules: ink actions on the stage, solid Interviewer Blue elsewhere, an AA End interview, no tracked capitals; text mode without voice decoration; the 800×600 coding overflow | review minors and detector |
| 7 | ADR-0103, the DESIGN.md stage sections, the proctoring contract's new eye-check reasons, the recruiter's eye-check label | — |

### Out, as C8-43 ("words and trust", next session)

- Terms before the system check, with what is recorded listed on the page and neutral rules instead of the red shield (D6).
- The self-view watermark and the look-away nudge timing (D6).
- "Need an adjustment?" on the interview card (D7).
- Help, forgot password, and "what to expect" (D8). The support contact on the apps panel *is* in C8-42.
- The thank-you screen (D9).

## Approaches considered

### Stage layout

- **A, recommended: the question leads the interviewer card.** A compact orb and state pill sit on one line at the card's top. Under them, the current question is the largest text on the stage. The live captions are smaller, below it. The cameras column narrows. This keeps the owner's reference structure (top bar, interviewer card, cameras) and fixes the hierarchy.
- **B: a full-width question banner under the top bar, with the orb shrunk into the top bar.** This gives the strongest emphasis. It discards the C8-12 reference look the owner chose, and the orb loses its presence as "the interviewer".
- **C: keep the large orb and lay a glass question card over it.** This is the smallest change. Decoration still outranks the question, and a glass layer over a moving orb hurts legibility.

### Apps gate

- **Recommended: one panel component shared by the system check, the rejoin screen and the Start refusal.** It groups the apps as "Open windows" and "Running in the background", re-checks on its own every 4 s, and moves on by itself once clear.
- **Rejected: a dialog,** because it interrupts the step flow.
- **Rejected: native "End task" buttons,** because Rust would kill processes on the candidate's PC, with privilege and trust problems.

### Eye check

- **Recommended:** accept a point after two misses, add a visible Skip, and skip the step for approved accommodations.
- **Rejected:** making the whole step optional with a skip before it runs, because it weakens the calibration everyone gets.

## Design

### 1. The apps gate names every app holding Start

The data and the rule don't change. Rust's `apps_to_close` returns `{ blocked, background, open }`. Start holds while any list is non-empty (`holds_start`, `appsVerdict`), unless the server allows open apps (C8-29).

The new `src/screens/prepare/apps-panel.tsx` (presentational) and `src/checks/app-list.ts` (pure) work like this:
- **Grouping.** `appList(apps)` returns two groups, each de-duplicated by display name and sorted by name:
  - **Open windows:** `blocked` plus `open`, merged, so it never shows which of them are blocklisted.
  - **Running in the background:** `background`.
- **Names.** The display name is the process name without `.exe`, keeping its case (`Slack.exe` → `Slack`). The window title is shown muted beside it, cut at 60 characters.
- **Never shown:** categories, rule names, or any word such as "blocked". The blocklist stays private, and only apps that are running appear.
- **Copy (en-US, en-IN):**
  - Title: "Close these apps to start your interview".
  - Lead: "The interview can't start while other apps are open."
  - Open windows: "Close each window, or right-click it in the taskbar and choose Close window."
  - Running in the background: "These run without a window. Quit them from their icon near the clock (the system tray), or press Ctrl+Shift+Esc, select the app and choose End task."
  - The title is plain ink, not danger red: this is an instruction, not a failure.
- **Re-checking.** While the panel shows, it looks again every 4 s and whenever the window regains focus (`useAppsRecheck`). "Check again" stays for keyboard and screen-reader users. When the look is clear, the panel announces "All clear" through its live region and the step moves on by itself.
- **Support contact.** When the profile's `organization.support_email` exists: "Can't close one? Email {company} at {email}." The address is shown as text and is selectable.
- **Where it appears:**
  - the system check step, in place of today's panel;
  - the rejoin screen, compact, under the countdown;
  - Prepare's Start refusal `apps-open`: a fresh look is taken and the panel shown above the Start bar.
- **Unchanged:** the failed look ("We couldn't check the apps…", advise) and the test server's "Continue anyway (test server)".

### 2. The eye check always finishes

In `src/screens/prepare/eye-step.tsx`, with the logic moved into a pure `src/prepare/eye-points.ts`:
- **Two misses accept the point.** The first miss on a point says, in muted text (not danger red): "We couldn't see your eyes clearly. Look at the number, then click it again." The second miss on the same point records it as **unread** and moves on: "Moving on."
- **Unread points mean a "failed" verdict.** A check with any unread point is `{ verdict: "failed", reason: "unclear" }`, carrying the readings that were taken. A complete check is judged as today (`judge`).
- **Skip the eye check.** A quiet button stays at the bottom centre of the overlay the whole time. It ends the check as `{ verdict: "failed", reason: "skipped" }` and completes the step.
- **Esc** leaves the overlay without finishing. The step stays open, and "Start the eye check" can be pressed again.
- **Accommodations.** When the briefing's `accommodations.approved` holds `relaxed_gaze` or `assistive_technology`, the step isn't shown. `steps()` gains an `eyes` flag. Gaze is then judged without a calibration, as it is after a failed check.
- **Step copy:**
  - Explain: "Look at five numbers on your screen and click each one. It takes about 20 seconds. If it doesn't work, you can still start your interview."
  - Remove "can be done once".
  - Summary when done: "Eye check done."
- **Types and labels.** `EyeCheck.reason` gains `"unclear" | "skipped"`, and `eyeCheckEvent` sends them unchanged. Two places are updated to match:
  - **The proctoring contract** gains the two reasons.
  - **The recruiter's label** for `GAZE_CALIBRATION_FAILED` (`backend/core/src/hirevion_core/reports/labels.py`) becomes reason-neutral: "Eye check failed or skipped". Its reason is shown in the event's details where the evaluation already shows them.

### 3. The question-first stage

**Talk layout at 1280×800:**

```
┌ [mark] Acme Talent · Backend Engineer          (problem chip) [⏱ 28:32] [End interview] ┐
│ ┌ interviewer card ───────────────────────────────────────┐ ┌ cameras (clamp 240–340) ┐ │
│ │ (orb 88px)  AI interviewer · Speaking…                   │ │ Main camera     ● Live  │ │
│ │                                                          │ │ [ 16:9 self-view ]      │ │
│ │ Question 3                                               │ │                         │ │
│ │ What would you do when a report needs data fresher       │ │ Side camera     ● Live  │ │
│ │ than the lag allows?                    ← pinned, full   │ │ [ phone ]               │ │
│ │ ─────────────────────────────────────────────            │ │                         │ │
│ │ Interviewer  …the lag allows?          (captions, small) │ │                         │ │
│ │ You          I'd read that one from the primary, …       │ │                         │ │
│ │ [ answer box — text mode only ]                          │ │                         │ │
│ │ ▁▂▃▅▃▂▁ voice strip — voice mode only                    │ │                         │ │
│ └──────────────────────────────────────────────────────────┘ └─────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

- **The pinned question** (`src/screens/interview/question-card.tsx`):
  - It shows `state.question.text`, which the agent already sends in `hv.state`. Its index is shown as "Question {n}", where n counts from 1; check `Question.index`'s base in `docs/api/contracts/interview-session.md` and add 1 if it is 0-based. Before the first question it says "Your interview is starting."
  - It is 1.5rem semibold (1.35rem below 900 px tall) and never clamped. When it's longer than its box, the block scrolls with a visible scrollbar.
  - It stays until the next question replaces it; then it is announced once (`aria-live="polite"`).
  - In text mode it is the question being answered, and the old "question in the transcript" note goes.
- **The captions** keep today's two rows (interviewer, then you). They are 0.95rem secondary text, sentence-case labels ("Interviewer", "You"), and at most 2 lines each. The `tail` trimming stays: they are captions now, not the question.
- **The orb** is 88px with its rings inside 132px, beside the state pill. The Real Sound Rule is unchanged.
- **Text mode** has no voice strip and no rings. The orb is static, and the pill says "Voice is off: type your answers".
- **The cameras column** is `clamp(240px, 26vw, 340px)` wide, down from about 39 %. Tile order is unchanged.
- **Stage notices** (`src/screens/interview/stage-notices.tsx`) form one region between the top bar and the grid, in every layout:
  - what it carries: reconnecting, "Turn on sound", voice unavailable, phone lost, proctoring and look-away nudges;
  - at most two at once, newest first;
  - reconnecting is `role="status"`, problems are `role="alert"`.
- **The coding layout** keeps the console in the workspace column. The interviewer card is replaced by a compact interviewer bar above the console, so the candidate still sees and hears the interviewer's state:
  - a 32px orb;
  - the state pill;
  - the latest caption on one line.
- **The design-notes layout** is unchanged apart from the notices region.
- **The 800×600 window:**
  - The workspace card pill wraps, so the grid never overflows.
  - The cameras column drops to the main camera alone, at 200px.
  - The question block scrolls.

### 4. Problems in words

- **The top bar.** While every item is healthy, the icons with their green dots stay. When any item is starting or has a problem, a chip in words replaces the icon row:
  - "Microphone problem: the interviewer may not hear you"
  - "Screen sharing problem"
  - "Camera problem: you may be flagged as absent"
  - "Reconnecting…"

  This is the Words Too Rule. With several items, the chip shows the worst and "+n more", and the full list is in its accessible name.
- **System-check rows** gain their word after the name ("Passed", "Needs attention", "Failed"), in the status colour. The status dot stays `aria-hidden`.

### 5. Buttons and type follow DESIGN.md's rules

- **`PillButton` primary:**
  - outside the stage: solid Interviewer Blue (`--accent`), no gradient (the Gradient Is the Mark Rule);
  - on the stage: ink on paper (the Ink Action Rule), as in Send answer and Submit code.
- **End interview** stays the one solid red, darkened to at least 4.5:1 with white (e.g. `#c62828`, 5.6:1), with no lighter gradient stop. Its label becomes sentence case, "End interview", everywhere.
- **Uppercase.** "AI INTERVIEWER" and "YOU" become "Interviewer" and "You" (the Mark Owns the Caps Rule). The wordmark and watermark keep theirs.
- **Undersized labels.** The detector's 10.8 px `subtitle-who` disappears with the new caption labels. No text is below 12 px.

### 6. Documents

- **ADR-0103.** It records the apps gate naming the apps, which amends the "no names" part of ADR-0074 (blocking unchanged). It records the eye check that always finishes, and the question-first stage, which revises ADR-0052's reference look.
- **Desktop DESIGN.md.**
  - Overview, Voice Orb, Live Transcript, Top Bar, Buttons and the Do/Don't lists are rewritten to the shipped stage.
  - It gains **The Question Holds Still Rule**: the current question is always on screen in full until the next one.
- **`docs/api/contracts/proctoring.md`** gains the two new reasons.
- **`PENDING_TASKS.md`** gets C8-42 done and C8-43 open. **`docs/STATUS.md`** gets C8-42.

## Data flow and errors

- **Apps.** `commands.appsToClose(rules)` feeds the pure `appList()`, which feeds `AppsPanel`. A look that fails twice shows the "couldn't check" advice as today. The recheck timer stops when the panel unmounts or the look is clear.
- **Eye check.** The point state machine lives in `eye-points.ts`, which is pure and tested. The overlay renders it. Store and event are unchanged in shape, apart from the reason union.
- **Question.** `state.question` comes from the session and from `hv.state` patches. With `null`, the card shows the starting line. A question without text is not expected (`Question.text` is required).
- **Notices.** The props are the same as today's `notices` plus the reconnecting flag, rendered by one component.

## Testing

All of these run with `pnpm exec vitest run <files>` in `ai-interviewer-desktop`, test first:
- **`app-list.test.ts`:** grouping, merging blocked into open windows, de-duplication, the `.exe` stripping, the title cut, and never exposing a category.
- **`eye-points.test.ts`:** two misses accept a point; all-read gives `judge`; unread gives `unclear`; skip gives `skipped`; the index advances.
- **`steps.test.ts`:** `eyes: false` drops the step, and Start's readiness without it.
- **`eye-check-store.test.ts`:** the new reasons round-trip; `calibrationOf` gives null for them.
- **`stage-notices.test.ts` or a logic module:** ordering, the cap of two, and roles.
- **`top-bar` status logic:** the worst item wins, "+n more", and the words.
- **`question-card` logic:** the starting line and the index text.

Elsewhere:
- **Python:** `uv run pytest -x -q` on the labels test.
- **The desktop e2e spec** (`e2e/desktop.e2e.mjs`) is updated to expect app names in the apps panel. It runs at the final gate, not per part.
- **Visual:** gallery and mocked-flow screenshots at 1280×800, 800×600 and in dark, checked against the craft floor and the review's P0s.

## Risks

- **Revealing app names reveals that those apps are blocklisted.** This is accepted by the owner: only apps the candidate runs are named, never the list.
- **Accepting unread points lowers calibration quality.** The check then reports `unclear` and the interview judges gaze uncalibrated, which is today's behaviour for a failed check.
- **The narrower self-view** might hide the candidate's framing problems. The main camera's tile keeps its status line.
