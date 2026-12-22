# ADR-0103: The question leads the interview, and nothing before it strands a candidate

- **Status:** Accepted (C8-42); amends ADR-0074 (its "no names" only), ADR-0073 (the eye check's end) and ADR-0052 (the reference look); its look and text mode superseded by ADR-0104
- **Date:** 2026-12-22
- **Sub-project:** C8-42 (the UI/UX review of 2026-12-18, desktop part 1 of 2)
- **Request:** the product owner, 2026-12-18:
  - fix the desktop blockers first;
  - name every app that holds Start, and keep blocking;
  - put the question first on the interview screen.
- **Design:** `docs/superpowers/specs/2026-12-18-c8-42-desktop-blockers-design.md`.
- **Plan:** `docs/superpowers/plans/2026-12-18-c8-42-desktop-blockers.md`.

## Context

The review scored the desktop app 21/40 and found three ways to lose a candidate:
- **The apps check** blocked Start without saying which apps, on rejoin too, inside its two minutes.
- **The eye check** was a full-screen overlay without an exit. A point that couldn't be read was asked for again, for ever.
- **The question** was cut three times over: the captions kept its last 260 characters, showed three lines of them, and lost the top line in a small window. In text mode, reading is the only channel.

A coding question also hid the interviewer's whole card, and with it every notice.

## Decision

1. **The apps check names every app that holds Start.** Blocking is unchanged (ADR-0074, ADR-0088).
   - Blocked and other open windows are listed together, so nothing says which the policy blocks. Blocked apps without a window are listed as "Running in the background". Each group says how to quit its kind.
   - Only running apps appear, and never a rule or its category, so the blocklist stays private.
   - The page looks again every 4 s and when its window comes back to the front, then goes on by itself. On rejoin, it rejoins.
   - The company's support address is shown for an app that won't close.
2. **The eye check always ends.**
   - A second miss on a point leaves it unread and moves on; the check then fails as `unclear`.
   - The candidate can skip it (`skipped`), and Esc goes back to the page.
   - It isn't asked when `relaxed_gaze` or `assistive_technology` is approved.
   - As before, a failed check is flagged for the recruiter and the interview starts. The label is now "Eye check failed or skipped".
3. **The question leads the interview screen.**
   - It is the largest text, in full, and stays until the next one. Its size follows its length. One too long for its place scrolls, by keyboard too.
   - Captions are separate, smaller, and always show the newest words.
   - The orb is 88 px beside its state. The cameras take at most 340 px (they took 39 % of the width).
   - In text mode nothing imitates a voice, and the answer box fills the card.
4. **Notices have one place, under the top bar, in every layout.** Two at most, newest first; one with a button is never left out. While coding, a slim bar keeps the interviewer's state and last words.
5. **Problems are written in words, and only true ones.** The camera, microphone and screen icons all follow the one recording. The design asked for "Microphone problem: the interviewer may not hear you", which would have been false, so the bar says "Recording problem".
6. **Buttons follow DESIGN.md:** Interviewer Blue outside the interview, ink inside it, and one solid red (5.6:1 light, 5.0:1 dark).

## Consequences

- A candidate can always finish the preparation, and can always read what they are answering.
- Naming an app tells its user that the interview doesn't allow it. Accepted: they are asked to close it anyway.
- A skipped or unclear check leaves gaze judged without a calibration, as after any failed check. A recruiter sees more of these warnings, and the event's `reason` says why.
- **Not built or run here:** the Rust stub counts questions from 0, as the server does (it counted from 1). This PC lacks the C++ build tools (B5), so its test and the desktop e2e, updated with it, wait for the final gate.
- C8-43 takes the review's other desktop findings: the Terms before the checks, help and a forgotten password, accommodations on the interview's card, the watermark, the look-away timing and the last screen.
