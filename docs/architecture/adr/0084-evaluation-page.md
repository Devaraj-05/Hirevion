# ADR-0084: The Evaluation page, the job's Evaluation tab and the background apps

- **Status:** Accepted (C8-27)
- **Date:** 2026-12-06
- **Sub-project:** C8-27, the sixth part of the web app redesign (C8-22 to C8-28; ADR-0079 to ADR-0083)
- **Request:** from the product owner on 2026-12-05: study each interview on an Evaluation page, with the conversation and the proctoring (the background apps, and three pictures for each look-away).
- **Owner's decision (2026-12-06, asked in this part):** "Add it to the desktop". The desktop reports each app with a window as it opens and closes.
- **Plan:** `docs/superpowers/plans/2026-12-06-c8-27-evaluation.md`.

## Context

- **The review workspace** (`/interviews/[id]/review`, ADR-0078) held:
  - the evaluation;
  - the recording and the transcript;
  - the integrity events;
  - the code;
  - the hiring panel and the screening panel.

  It was reached from one interview at a time. Nothing listed a job's finished interviews.
- **What the desktop recorded about apps:**
  - the processes running at the start (`PROCESS_INVENTORY`, ADR-0046);
  - the blocked apps (`BLOCKED_PROCESS_DETECTED`);
  - the switches between apps (`APPLICATION_FOCUS_CHANGE`).

  So an ordinary app opened or closed during the interview left no time. The owner chose to add that to the desktop rather than show only the blocked apps.
- **The desktop reports a blocked app once per process.** ChatGPT runs as about a dozen processes, so one app was a dozen alerts, rows and pictures at the same moment.
- **The look-away pictures** (C8-20) are taken by the desktop and the phone after a look-away. Interviews held before a build that takes them have look-aways with no pictures.

## Decision

1. **The desktop reports the apps with a window** (`crates/event-queue`).
   - **`APPLICATION_OPENED`** is sent when such an app starts during the interview, or when an app already running shows its first window.
     - It covers any process outside the interview's own process tree.
     - Its details are the pid, the name, the publisher (from a valid signature only), the start time and `already_running`.
   - **`APPLICATION_CLOSED`** is sent when an app that had a window exits. Its details are the pid, the name and `already_running`.
   - **Privacy:** neither carries window titles or the path.
   - **On the server,** both are INFO under the `processes` check (`proctoring.md`, the catalogue, the rules and the labels).
2. **Records are not findings.**
   - `catalogue.RECORDS` is the start inventory and the two new events.
   - The analytics, the figures and the integrity counts leave them out, as they already left out the inventory.
   - The Proctoring tab's events list hides them, since the apps list shows them.
3. **`GET /api/v1/proctoring/{interview_id}/applications`** (core `proctoring/applications.py`).
   - **Access:** `reports.proctoring.view`, within the reader's scope (404 outside it), with an EXPECTED row in the authorization matrix.
   - **Audit:** `proctoring.applications_viewed`, once per five minutes, like the report.
   - **One row per run of an app.**
     - **The start inventory:** its apps with a window are already running, counted by name.
     - **One app, many processes:** an app's processes join its open run, by pid and then by name, so they make one row. It closes when the last of its windowed processes exits.
     - **A blocked app:** the row is marked blocked, with its category's name from `app_categories`. A blocked app that was running at the start has no opening time.
     - **Focus switches:** counted by name, with how long the candidate spent there.
   - **Each row:**
     - the name and the publisher;
     - when it opened, or "already running";
     - when it closed, or "still open";
     - how long it was open;
     - blocked, with its category;
     - the number of switches and the time away.
   - **Never returned:** window titles or paths, since they can hold private text or the user's name.
4. **The interview list** gains `status_group=finished` (completed, evaluating, evaluated). `InterviewSummary` gains `started_at` and `ended_at`, which moved up from the detail response.
5. **The Evaluation page** (`/evaluation?job=&interview=&tab=&t=`, for `reports.interview.view`, in the sidebar).
   - **The pickers:**
     - the job picker, which moved to `src/jobs/job-picker.tsx` so the Interviews page shares it;
     - the candidate picker: the job's finished interviews, searchable, each with its date and score.

     An interviewer, who can't list jobs, gets only the candidate picker.
   - **Before a choice:** with no job, "Choose a job to see its evaluations". With a job, its finished interviews.
   - **The header:**
     - the candidate, their email and the reference;
     - the job (a link to its Evaluation tab);
     - the date and the length;
     - the AI score with its band in words;
     - the Result, as on the Interviews page.
   - **The tabs,** kept in the URL. Each stays mounted once opened, so the recording keeps its place.
     - **Summary:** the interview summary, the evaluation card and the scores.
     - **Conversation:** the player, the transcript under it and the notes beside it. `?t=` moves it to a moment, and leaving the tab pauses it.
     - **Proctoring:** see point 6.
     - **Code:** only when the interview set a coding question.
   - **Every time on the page** (an app, a picture, an event, a quote) opens the conversation at that moment.
6. **The Proctoring tab.**
   - **Background applications:** the rows of point 3.
     - Blocked is a red badge with the category's name in words.
     - "Already running" and "Still open" are said in words.
     - The times are buttons that play from there.
   - **Footage:** a row for each look-away, whether or not it has pictures, and a row for any other moment with pictures.
     - **Each row:** the time, what happened ("Looked left", or the alert and its app) and how long. Then Screen · Main camera · Side camera, each labelled, with "Not captured" where a source sent nothing.
     - **A row with no picture at all** keeps its three labelled tiles, but shorter.
     - **One app's repeated alerts:** alerts of the same kind for the same app within a minute share one row ("11 alerts"), with the first pictures for each source.
     - **The lightbox** shows each picture, with previous and next. The signed links' expiry and failures are handled as in ADR-0048.
   - **The events:** to confirm or dismiss, without the records.
   - **Times on the interview's clock:** measured from the interview's `started_at`. The recording's own anchor isn't fetched here, because that read is an audited recording view.
7. **The job's page** gains an Evaluation tab (for `reports.interview.view`): the job's finished interviews, with the date, the AI score and the Result. Each opens the page.
8. **The Interviews table's** "Open evaluation" goes to `/evaluation?job=&interview=`.
9. **Removed from the web app** (the server keeps every API):
   - the `/interviews/[id]/review` route and its manifest entry;
   - `review-workspace.tsx`, `hiring-panel.tsx` (the ratings), the screening panel, the export card and `reports/candidate-report-card.tsx`;
   - `analytics-panel.tsx` with its tests;
   - the live proctoring snapshot and socket calls;
   - the API calls and messages nothing uses now.

   `src/review/` keeps what the page uses: the player and its sync, the transcript, the notes, the events, the code and the scores.

## Deviations from the plan

- **The route path:** `/api/v1/proctoring/{interview_id}/applications`, beside the proctoring report and evidence, not under `/interviews/{id}`.
- **No recommendation in the header.** As in ADR-0083, the evaluation has none, so the score's band is shown in words.
- **One row per app, not per process.** The live interview showed ChatGPT as eleven blocked processes. The fold joins them, and the Footage folds their alerts.
- **The interviewer gets the Evaluation link** in the sidebar, since `reports.interview.view` is theirs. The manifest names SP-17 as the route's owner.

## Consequences

- **A recruiter studies a job's interviews in one place,** and every moment links to the recording.
- **The apps list needs a new desktop build.** Interviews held on an earlier build show only the apps with a window at the start and the blocked apps, with no closing times.
- **Look-aways from before the C8-20 build** show their rows with three "Not captured" tiles.
- **The pictures need the storage origin in the CSP** (`HV_STORAGE_PUBLIC_ORIGIN`, ADR-0048). A local `next start` without it shows "Couldn't load the picture".
- **The golden-path auth spec** still opens the review page. Like the specs ADR-0083 named, it is left for the end-of-build gate. (2026-12-31: `hv whole-path` replaced the golden-path spec, [ADR-0165](0165-the-whole-path-in-one-run.md).)
