# C8-20 and C8-21: three pictures for a look-away, and a clean review workspace — design

The product owner, 2026-12-04:

- "Will it capture looking outside the screen, looking down or looking up or away from the
  screen? When the candidate is looking away from the screen, capture the full screen and the
  main camera (only the candidate) and also the third eye at the same time; these three images
  should be displayed in one row as one event."
- "The 'open the review workspace' page is totally messy and sloppy; make a clean, modern
  design (apple-design)."

The owner chose:
- **Severity:** looking away stays a **warning** (PRD §57), and it always gets its three
  pictures.
- **The phone's picture** comes from the **vision agent at full quality**.
- **Wireframes:** the two wireframes below were approved ("implement both").

## C8-20 — three pictures for a look-away (wireframe 2)

```
⑥ FILTERS   Event [ Every event ▾ ]   Severity [ Every severity ▾ ]    6 of 9 events
⑦ EVENT ROW ● Looking away · Warning · at 6 min 41 s
   [ SCREEN at 6:41 ]  [ WEBCAM at 6:41 ]  [ PHONE (third eye) ]
⑦ EVENT ROW ● Phone seen in the camera · Critical · at 9 min 03 s
   [ WEBCAM at 9:03 ]
```

- **Looking up counts.** `GazeDirection` gains `up`, on both the resting-pose rule (a new `pitchUp` bound, default 0.1, widened by the relaxed-gaze accommodation like the others) and the eye check's calibrated rule (above the screen by more than the margin). The look-away warning and `GAZE_DEVIATION` cover it.
- **Three captures for a look-away:**
  - `captures_for(event, source)` gives `GAZE_DEVIATION` the screen, the webcam and the third eye; other events keep their one picture (ADR-0075).
  - The third eye is asked only when the interview uses one (`policy.third_eye` isn't `off`).
  - The cap counts each picture.
- **The desktop answers the screen and the webcam** as today; `pending_requests` hands it only those captures.
- **The vision agent answers the third eye.**
  - On each frame it checks (about once a second), it asks `ProctorEngine.third_eye_requests` for open third-eye requests of its interview.
  - For each, it uploads that frame and calls `ProctorEngine.third_eye_snapshot(request_id, snapshot)`, which fills in the row: blob, size, hash, and status `uploaded`.
  - A request nobody answers expires after 2 minutes, as today: no phone paired, or the vision agent not running. The page counts it as "not taken".
- **The Integrity tab groups pictures by event:**
  - one row per event, with its dot, name, severity in words, time and review state;
  - the pictures in the order screen, webcam, phone;
  - the filters work on events;
  - a click enlarges a picture, and Previous / Next run across all pictures in order.
- **Recorded in:** ADR-0077.

## C8-21 — the review workspace (wireframe 1)

```
① HEADER   ← Back · Review: name (ref) · job · AI 2.2/10 [Weak] · Integrity ● · length · [reports]
② PLAYER (wide, left)  ( Camera | Screen | Conversation )  ▶ ━━●━━ 4:12/14:15
③ TRANSCRIPT under the player: follows it; a click jumps there
④ TABS  Evaluation | Integrity | Code | Candidate release
⑤ DECISION PANEL (right, sticky): hiring status, recommendation, notes at the moment
```

- **① Header:**
  - the back link, the title and the job;
  - the `InterviewSummary` strip of C8-19 (the AI's score band, the integrity level, the length);
  - the report links once. The "Export reports" card goes.
- **② Player:**
  - one large player with a segmented switch: Camera, Screen, Conversation.
  - A track that isn't ready says so in words ("The video is being prepared", "Nothing was recorded"), never a status code.
- **③ Transcript:**
  - under the player, full width of the left side;
  - the line being played is highlighted and kept in view;
  - a click on a line moves the player there.
- **④ Tabs:**
  - **Evaluation:** the scores, skills, and each question with its answer and the reviewer's own scoring, plus agreement;
  - **Integrity:** the proctoring events, grouped by kind with counts and times; a click moves the player to the moment;
  - **Code:** the code and its review;
  - **Candidate release:** the release form.
- **⑤ Decision panel:**
  - **Contents:** the hiring status and its change, the reviewer's recommendation form, and notes stamped with the player's moment, with the history.
  - **Placement:** sticky on wide screens; below the left side on narrow ones.
  - The screening result moves to a line under the recommendation.
- **The look (apple-design):**
  - quiet hierarchy built from weight, size and spacing; hairline dividers instead of heavy borders;
  - the app's cards and tokens, light and dark; type tracking by size;
  - controls answer on press, and reduced motion is respected;
  - keyboard reachable: the segmented switch is a radio group, tabs are tabs.
- **Recorded in:** ADR-0078.

## Not in scope

- **Installing ffmpeg.** The owner hasn't confirmed it; the player says when a video is still being prepared.
- **Changing severities.** Looking away stays a warning.
