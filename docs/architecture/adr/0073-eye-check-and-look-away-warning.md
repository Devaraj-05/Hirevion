# ADR-0073: The eye check before Start, and the look-away warning

- **Status:** Accepted (C8-16)
- **Date:** 2026-12-02
- **Sub-project:** C8-16 (the owner's review of 2026-12-02, part 3 of 4)
- **Request:** the product owner, 2026-12-02:
  - "if the candidates looking here and there and give him a warning like dont look away from the screen";
  - the eye check: five points, top-left, top-right, bottom-right, bottom-left, then the centre, "check whether candidate face is looking straight to the screen or not";
  - then: "no retries but make sure you need to identify the candidate look whether he is looking at center of the screen or not. capture 5 clicks perfectly".
- **Design:** `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md`.
- **Plan:** `docs/superpowers/plans/2026-12-02-c8-16-eye-check.md`.

## Context

- **Gaze judging today:** gaze (SP-15b, ADR-0054) is judged against the candidate's "resting pose": the median of the first ~40 readings of the interview, whatever the candidate looked at then.
- **No on-screen warning:** nothing warned the candidate on screen. The desktop's `vision.nudges` texts existed but were never shown. The server warns after 10 s of looking away and never calls gaze critical on its own (PRD §57).

## Decision

1. **The eye check is the last preparation step** (`eyes`, after the phone), so the interview's clock isn't running.
   - It runs full screen, as the interview does, so its corners are the interview's corners.
   - Five numbered points appear one at a time: 56 px across, 32 px from the edges, then the centre.
2. **Each click is captured cleanly.**
   - Its reading is the median of the face landmarker's one-face readings from 200 ms before to 300 ms after the click: head turn, head tilt, and the eyes' look across and down.
   - With no clear reading (no face, two faces), the click doesn't count and the same point stays: "We couldn't see your face clearly. Keep your face in view and click 1."
3. **The centre is judged once, with no retries.** Head and eyes go on one scale (each 1 at the default "looking away" bound).
   - **Corners too close:** the four corners must span at least 0.6 on both axes; closer than that, the corners weren't looked at.
   - **Not centred:** the centre must fall in the middle half of the span on both axes.
   - The verdict isn't shown to the candidate, and the interview starts either way.
4. **Recorded as numbers only.**
   - Kept on the computer per interview (local storage): the five readings, the verdict, and the time.
   - Sent once as a proctoring event when the interview's proctoring session opens. Two new client events:
     - `GAZE_CALIBRATED`, fixed INFO;
     - `GAZE_CALIBRATION_FAILED`, fixed WARNING, with `reason` `not_centred`, `corners_too_close` or `unavailable` (the camera or face tracking didn't start).
   - These events run whatever the proctoring level checks, because the check protects the interview itself.
   - Labels: the reports say "Eye check failed: not looking at the centre of the screen", and the web app has both events' labels in both locales.
   - A reconnect (C8-9) finds the check again and doesn't send it twice.
5. **Gaze in the interview uses the check.**
   - With a passed check, looking away means more than a quarter of the span past the corners: left, right or down. Coming back needs a fifth (hysteresis). Looking up counts as the centre (the server knows left, right and down).
   - Without a passed check, the resting pose is used as before.
6. **The candidate's warning.**
   - After 3 s looking away the screen says "Please keep your eyes on the interview screen."
   - After 3 s with no face it says "We can't see your face. Please stay in front of the camera."
   - It hides when the candidate looks back, and the same words come at most once every 30 s.
   - It runs on the face landmarker whatever the policy checks (`trackGaze`). When the policy doesn't check gaze, that tracking reaches the warning only, never the signal engine, so no gaze event is raised that the level didn't ask for.
7. **The e2e stub** (debug-only `HV_DESKTOP_STUB`, now `AppInfo.stub`): the eye check reads canned looks at each point, as the phone preview shows a canned picture, so the e2e walks the five points with a fake camera.

## Consequences

- The recruiter sees whether the candidate looked at the centre of the screen before the interview, and gaze events are judged against this candidate's screen rather than the first seconds.
- The candidate is told at once when they look away, long before the server's 10 s warning.
- The face landmarker now runs in every interview (about 7 readings a second with one face), not only under gaze-checking levels.
- A failed check is information for a reviewer, not proof (PRD §57). Webcam position and glasses can affect it, which is why it never blocks the start.
