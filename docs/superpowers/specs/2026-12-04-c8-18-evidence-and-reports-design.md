# C8-18 and C8-19: a picture for every proctoring event, and clear reports — design

The product owner's request of 2026-12-04, after taking a spoken interview and opening its
recruiter pages:

- "Improve the analytics and evaluation metrics of the interview in the admin and recruiter
  pages; maintain clear and user-friendly reports."
- "You have not been capturing the images when the candidate is looking away from the screen.
  You need to capture all the proctoring events of the candidates, so the admin or interviewer
  will check the images."

Approved on 2026-12-04, in two parts built in this order.

## What the run showed (interview `01a23f5a-…`)

- **The interview page:** about 12,600 px of one scroll: overview cards, analytics, an
  integrity part with 24 evidence tiles, monitoring, the transcript, the evaluation, prepared
  questions and history. The report page is about 11,500 px of tables.
- **The AI's scores showed as "—":** the evaluation gate hides them until a reviewer has
  scored every question ("0 of 13 scored").
- **Pictures:**
  - Only CRITICAL events ask for them (`plan_followups` → `request_snapshots`), at most 40 per
    interview. The run had 12 critical "blocked application" events, so 24 pictures, all
    uploaded and verified (`bytes` and `sha256` set).
  - Looking away (`GAZE_DEVIATION`) is never critical (PRD §57), so its 6 events had none.
- **"Couldn't load the picture":** the web app had been started without
  `HV_STORAGE_PUBLIC_ORIGIN`, so its CSP blocked the storage origin. This was an environment
  fault, fixed by restarting the web app with the variable set.

## Part 1 — C8-18: a picture for every proctoring event

- **Which events:** every event that is raised (new, or worse than before) at WARNING or
  CRITICAL asks for a picture. INFO events don't.
- **Which picture, by the event's source:**
  - `camera` and `audio` events get the **webcam**. That covers face missing, a second face,
    looking away, a phone, an obstruction, distance, and another voice: the room is what
    matters.
  - `native`, `screen` and `editor` events get the **screen**. That covers a blocked app,
    switching apps, a minimised window, a window on top, a display change, a capture-excluded
    window, a remote session, and leaving the code editor.
  - `third_eye` events keep the vision agent's own phone pictures (C7).
  - `interview` events (a telemetry gap, an interruption) get none.
- **No floods:**
  - At most one picture per event name every 30 s.
  - At most 120 per interview (was 40).
  - Both can be changed in the policy (`evidence.snapshots.cooldown_seconds`, `max`).
  - A CRITICAL escalation of an episode that already got a picture gets one more if the
    cooldown allows.
- **Delivery is unchanged:**
  - The request reaches the desktop in the next heartbeat answer, every 5 s. The webcam
    picture comes from the webview's camera and the screen from Rust's capture. The upload is
    hash-verified. A request expires after 2 minutes.
  - A look-away is raised after 10 s of looking away while it continues, so the picture,
    taken within about 5 s, shows it.
- **Policy defaults:** existing snapshots without the new keys behave as the new defaults: WARNING
  and above, 30 s, 120. `evidence.snapshots.enabled: false` still turns pictures off.
- **Tests (pytest):**
  - a WARNING `GAZE_DEVIATION` asks for one camera picture;
  - a WARNING `APPLICATION_FOCUS_CHANGE` asks for one screen picture;
  - INFO asks for none;
  - a second one within 30 s asks for none, and after 30 s it asks again;
  - the cap is respected;
  - `third_eye` and `interview` events ask for none;
  - escalation to CRITICAL;
  - the existing CRITICAL tests keep passing, with their captures updated to the new mapping.
- **Recorded in:** ADR-0075 (amends ADR-0048's "critical only").

## Part 2 — C8-19: clear, user-friendly interview analytics and evaluation

- **The interview page (`/interviews/[id]`):** a summary first, then tabs.
- **The summary header:**
  - the candidate, the job, the status and the interview's date and length;
  - the AI's overall score out of 10 and its recommendation;
  - the integrity level, with a coloured dot **and** words:
    - "Clean": no warning or critical event a reviewer hasn't dismissed;
    - "Some concerns": warnings only;
    - "Serious concerns": any critical event.
  - The actions: "Open the review workspace" and "Export PDF".
- **The tabs:**
  1. **Overview:**
     - **The scorecard:** the overall and communication scores, a bar per skill with its
       score and question count, and the averages per evaluation criterion across the
       answered questions (relevance, correctness, completeness, technical depth, reasoning,
       clarity, communication, evidence).
     - **The evaluation's strengths and concerns**, as lists.
     - **Integrity at a glance:** counts by severity, and the three most serious events with
       their time and kind. "See the pictures" opens the Integrity tab.
  2. **Questions & answers:** one card per question in order, with:
     - the question and its skill, level and source;
     - the candidate's answer, with "Show more" past four lines;
     - the AI's score with its one-line reason and the criteria;
     - the live analysis's verdict, the wait and the speaking time;
     - the coding answer's code and its review, for the coding question.
  3. **Integrity:**
     - the timeline;
     - the events grouped by kind, with counts and severities;
     - the evidence pictures in a grid, with a filter by kind and severity, each picture with
       its event, source and time. A click enlarges it in a dialog, with the previous and next
       pictures.
     - The pictures load when this tab is opened. Opening it is the audited look of ADR-0048;
       its five-minute links and "Load the pictures again" stay.
  4. **Transcript:** today's transcript card.
  5. **Details:** the policy, emails, accommodations, reviewers, prepared questions, monitoring
     and history cards, as today.
- **The AI's scores show at once** (owner, 2026-12-04):
  - The interview page drops the evaluation gate. The scores are labelled "AI evaluation".
  - A reviewer's scores still override them when the reviewer scores (the review workspace is
    unchanged).
- **The report page (`/reports/interview/[id]`)** starts with the same summary (header and
  scorecard) above its existing sections. The PDF's first section is already the executive
  summary; it is unchanged.
- **The look:** the app's cards (C8-13), Apple-like, light and dark. Charts use the app's
  palette, and every score has its number as well as its bar. Each tab lays out on one screen
  width without sideways scrolling. Tabs are keyboard reachable, and each tab's panel is
  labelled.
- **Data:** the existing `GET /interviews/{id}/analytics`, the evaluation endpoint and the
  evidence endpoint. The per-criterion averages and the strengths and concerns come from the
  evaluation. A new field is added to the analytics answer only if a value isn't already
  there.
- **Tests:**
  - Vitest: the integrity level rule, the criteria averages, the tab structure, the gate
    removed, the picture filter;
  - the web suite;
  - before and after screenshots, light and dark, of the interview page and the report.
- **Recorded in:** ADR-0076 (supersedes the interview page's part of the evaluation gate;
  amends ADR-0047 and ADR-0048's placement).

## Constraints

- **Repository rules:** synthetic data only; CLAUDE.md read-only; commits as Devaraj-05
  without attribution; no code review (owner).
- **Audit:** every picture look is audited (ADR-0048). The pictures are for the hiring team
  only; candidates never see them.
- **Privacy:** pictures are stored as today, with the interview's retention (D5-1). No new
  kind of personal data is collected: the webcam and screen were already captured for
  critical events and recorded throughout.
