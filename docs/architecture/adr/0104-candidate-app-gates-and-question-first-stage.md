# ADR-0104: The apps gate names its apps, the eye check has an exit, and the stage is question first

- **Status:** Accepted
- **Date:** 2026-12-22
- **Amends:**
  - ADR-0074: only its "no names" part. What holds Start back doesn't change.
  - ADR-0073: a point can be accepted without a reading, and the check can be skipped.
  - The interview screen of C8-12 and C8-14 (the owner's reviews of 2026-11-22 and 2026-12-02).
- **Request:** the owner's decisions of 2026-12-18 on the UI/UX review (`docs/reviews/2026-12-18-ui-ux-review.md`, findings D1 to D5).

## Context

The review found that an honest candidate could be stopped before the interview, or not be able to read the question in it:

- **D1:** the apps gate blocked Start, and a rejoin with its two-minute window, without naming one app.
- **D2:** the eye check was a full-screen overlay with no exit. A click without a clear face reading repeated the same point for ever, for a verdict that never blocks the interview.
- **D3:** the question was cut three times: to its last 260 characters, to three lines, and by a bottom-aligned overflow. Screen readers got the cut text too.
- **D4:** a coding question hid the interviewer's card, and with it every notice.
- **D5:** a problem was a "!" on an icon.

## Decision

### The apps gate names what holds Start

- **Every app that holds Start is named**, on the preparation page's check, on its refusal at Start, and on the rejoin screen (`AppsToQuit`):
  - **Open windows:** the blocked apps with a window and the other open apps, in one list by name, with the window's title when it says more;
  - **Running in the background:** the blocked apps without a window.
- **How to quit each kind** is under its list, and the organisation's `support_email` (or its name, without one) is there for an app that can't be stopped.
- **What blocks is unchanged:** every app the look finds, windowless blocked ones included. Harmless tray apps were never checked; the windowless entries are such things as remote-access services. `appsVerdict` and the native Start command are untouched.
- **The blocklist stays private:** only running apps are named. The open-windows list doesn't say which ones the policy blocks, and no category is shown. A name under "Running in the background" does tell that the app is blocked; the owner accepted that.
- **It looks again** when the window gets the focus back, besides Check again and Rejoin now. On the rejoin screen, a look that finds nothing rejoins at once.

### The eye check always ends

- **Two misses** at a point accept it, flagged, and move on (`src/interview/eye-check.ts`).
- **"Skip for now"** is beside the start button and in the overlay at all times; Esc does the same. A skipped check can still be taken before Start, and then replaces the skip.
- **The candidate is told first** that the interview can start either way, and that the hiring team sees a skip.
- **It is recorded in the existing event**, `GAZE_CALIBRATION_FAILED` (WARNING), so the server doesn't change:
  - `reason: "skipped"`; or
  - `reason: "unclear_points"` with `unclear_points`, the numbers (1 to 5) of the points accepted without a reading.
- A check with a missing point isn't judged and gives no calibration: gaze is judged against the resting pose, as after any failed check.

### The stage is question first

- **The current question is pinned in full** (`PinnedQuestion`), from `state.question`, until the next one, also after the answer is sent. It scrolls in its own focusable block: over the interviewer while talking, over the console or notes pad when one is open.
- **Live captions are separate** and show the latest whole lines. Screen readers get the interviewer's full turn once it is final. In text mode nothing is spoken, so there are no captions, and each new question is announced instead.
- **The orb is smaller and gives way first.** It turns into a small orb beside its state when the question is long, or an answer box or workspace is open.
- **The coding layout keeps the interviewer:** the small orb, its state and its latest words, over the cameras.
- **Notices have their own row** between the bar and the cards, in every layout.
- **Problems are in words.** One chip takes the bar's icons' place, and a notice says what it means and what to do. One failed recorder is one problem, though it touches three devices. The main camera's tile says "Live" while its picture shows. Every system-check row writes its result.
- **Buttons are solid:** ink on the stage, blue elsewhere, flat red for End Interview. All meet AA in both themes (4.57:1 at the lowest, End Interview in the dark theme).
- **The desktop `DESIGN.md`** is rewritten from this code.

## Consequences

- A candidate always sees what to close and whom to ask, and can always reach Start past the eye check.
- A candidate can skip the eye check at will. The recruiter sees it as a warning, and gaze is judged less precisely in that interview.
- **The recruiter's wording is behind.** The web app and the reports label `GAZE_CALIBRATION_FAILED` "Eye check failed: not looking at the centre", whatever its `reason`. For a skip that is wrong, as it already was for `unavailable`. The reason is stored; showing it needs a change in the recruiter app and in `reports/labels.py`.
- **Recording problems aren't told apart by device:** the services report one "recording" part, so the words are "camera, microphone or screen".
- **Not decided here** (the review's D6 to D8): the Terms before the system check and their tone, accommodations offered earlier (skipping the eye check for relaxed gaze among them), and help on every screen.
