# ADR-0075: A picture for every proctoring event

- **Status:** Accepted (C8-18); amends ADR-0048
- **Date:** 2026-12-04
- **Sub-project:** C8-18 (the owner's request of 2026-12-04, part 1 of 2)
- **Request:** the product owner, 2026-12-04: "You have not been capturing the images when the candidate is looking away from the screen. You need to capture all the proctoring events of the candidates, so the admin or interviewer will check the images."
- **Design:** `docs/superpowers/specs/2026-12-04-c8-18-evidence-and-reports-design.md`.
- **Plan:** `docs/superpowers/plans/2026-12-04-c8-18-a-picture-for-every-event.md`.

## Context

- **CRITICAL events only:** only a CRITICAL event asked the desktop for pictures (`plan_followups` → `request_snapshots`), at most 40 per interview. It asked for a screen picture, plus a webcam one when the camera mattered.
- **Looking away never qualified:** PRD §57 keeps looking away a warning at most, so `GAZE_DEVIATION` never got a picture.
- **The owner's run:** the run of 2026-12-04 had 24 pictures for 12 critical "blocked application" events and none for its 6 look-aways.

## Decision

1. **Every event raised at WARNING or above asks for one picture.** "Raised" means created, or worse than before. INFO events don't ask.
2. **The picture follows what the event is about:**
   - `camera` and `audio` events get the **webcam**: face missing, a second face, looking away, a phone, an obstruction, distance, another voice.
   - `native`, `screen` and `editor` events get the **screen**: blocked or other apps, focus, windows, displays, capture-excluded windows, remote sessions, the code editor.
   - `third_eye` events keep the vision agent's phone pictures.
   - `interview` events have nothing to show.
3. **No floods:** at most one picture per event name every 30 s, and 120 per interview (was 40). An escalation to CRITICAL gets another picture when the cooldown allows.
4. **The policy can change it:** `evidence.snapshots.{enabled, min_severity, cooldown_seconds, max}`. Missing keys take the defaults, so pinned snapshots follow the new rule.
5. **The rule is two pure functions** in `proctoring/evidence.py`: `capture_for(source)` and `snapshot_wanted(...)`. Its state (the count and the last time per event name) lives in the session's `nudges` record, beside the nudges.
6. **Unchanged:**
   - the delivery: the heartbeat's answer, every 5 s, and the request's 2-minute life;
   - the hash-verified upload;
   - the audited, hiring-team-only viewing of ADR-0048.

## Consequences

- The reviewer sees the candidate looking away, the phone or the second face, and the screen behind a focus change or a blocked app. The pictures are taken within about 5 s of the event being raised, while the episode still runs.
- A critical camera event now gets the webcam picture only; ADR-0048 also asked for the screen. The screen recording still covers the moment.
- **More pictures are stored:** up to 120 per interview, under the interview's retention (D5-1).
