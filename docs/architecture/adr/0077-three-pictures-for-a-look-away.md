# ADR-0077: Three pictures for a look-away, in one row

- **Status:** Accepted (C8-20); amends ADR-0075 and ADR-0073
- **Date:** 2026-12-05
- **Sub-project:** C8-20 (the owner's request of 2026-12-04)
- **Request:** the product owner: "Will it capture looking outside the screen, looking down or looking up or away from the screen? When the candidate is looking away from the screen, capture the full screen and the main camera (only the candidate) and also the third eye at the same time; these three images should be displayed in one row as one event."
- **The owner's choices:** looking away stays a warning; the phone's picture comes from the vision agent at full quality; wireframe 2 of the design was approved.
- **Design:** `docs/superpowers/specs/2026-12-04-c8-20-look-away-pictures-and-review-design.md`.

## Decision

1. **Looking up is looking away.** `GazeDirection` gains `up`:
   - the resting-pose rule uses a new `pitchUp` bound (0.1), widened by the relaxed-gaze accommodation;
   - the eye check's calibrated rule counts more than the margin above the screen;
   - the episode counts it like the other directions, and the candidate's look-away warning and `GAZE_DEVIATION` cover it.
2. **A look-away asks for three pictures at the same moment:**
   - `captures_for("GAZE_DEVIATION", …)` is the screen, the webcam and the third eye. The third eye is asked only when the interview uses one (`policy.third_eye` isn't `off`).
   - Other events keep their one picture (ADR-0075). The cap counts each picture, and a look-away near the cap keeps the first of its three that fit.
3. **The desktop takes the screen and the webcam** as before: `pending_requests` now hands it only those captures.
4. **The vision agent takes the phone's picture.**
   - On each frame it checks (about once a second), `ThirdEyeWatcher` asks `ProctorEngine.third_eye_requests` for open requests of its interview.
   - It stores that frame once per request, and files it with `ProctorEngine.third_eye_snapshot` (blob, size, hash, status `uploaded`).
   - A copy no request takes is deleted. A request nobody answers expires after 2 minutes (no phone paired, or no vision agent), and the page counts it as not taken.
5. **One row per event** in the interview page's Integrity tab:
   - the event's dot, name, severity in words, time and review state;
   - its pictures in the order screen, webcam, phone, each with its source and time;
   - the filters choose events ("1 of 2 events");
   - Previous / Next in the enlarged view run across every picture in that order.

## Consequences

- A reviewer sees, for each look-away, what was on the screen, where the candidate looked, and the desk and the room, side by side.
- Looking up past the bound is now a look-away; a candidate thinking with their eyes up for 10 s gets the warning. The server's rules still keep gaze from being critical on its own (PRD §57).
- The vision agent queries for requests once a second per interview: a small indexed query.
- Phone pictures need the phone paired and the vision agent running, as a real interview has.
