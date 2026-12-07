# ADR-0088: The server decides whether Start waits for open apps, and every background app is recorded

- **Status:** Accepted (C8-29)
- **Date:** 2026-12-07
- **Amends:** ADR-0074 (no start with background apps: its debug-only switch is replaced) and ADR-0084 (the Evaluation page's apps list gains the background apps).
- **Request (owner, 2026-12-07):** "if i close all the background apps docker and vs code also will close right ... for testing give me another option when i deploy it on server we can strictly test the background apps, but you need to record every background apps that are running during the interview."
- **Owner's answers:** "Build it now" and "Server decides".
- **Plan:** `docs/superpowers/plans/2026-12-07-c8-29-background-apps-server-policy.md`.

## Context

- **Today (ADR-0074):** Start waits until every running app is closed. The only way past it is a debug-build switch (`HV_DESKTOP_ALLOW_OPEN_APPS=1`), so the installed .exe can't be tried on a PC that runs Docker and VS Code.
- **The recruiter's list (ADR-0084)** shows the apps with a window and the blocked ones. A program running without a window is only in the raw process list at the start; one that starts later isn't recorded at all.

## Decision

### The server decides how strict the apps check is

- **The setting:** `HV_INTERVIEW_OPEN_APPS` = `allow` or `close` (core `interview_session/open_apps.py`).
- **The rule:**
  1. `HV_ENVIRONMENT=production` always gives `close`, whatever the setting says.
  2. Otherwise the setting, when it is set.
  3. Otherwise `allow` on a `development` or `test` server, and `close` anywhere else (a staging server is strict unless told).
- **The briefing** carries it as `open_apps` (`GET /interviews/{id}/briefing`). A server from before this part sends nothing, which the desktop reads as `close`.
- **With `allow`:**
  - the apps check still looks and shows the same warning, with "Continue anyway (test server)";
  - the native Start command doesn't refuse, and rejoining isn't held back;
  - everything running is recorded as with `close`.
- **The debug-only switch is removed** (`HV_DESKTOP_ALLOW_OPEN_APPS`, `allow_open_apps`). A debug and a release build behave the same; the server they talk to decides.

### The desktop records every background app

- **A background app** is a process:
  - outside the interview's own processes;
  - with an executable path outside the Windows directory (`X:\Windows\…`); a process without a readable path is left out too;
  - of an app (a name, in any case) that hasn't shown a window. An app with a window is followed as before (ADR-0084).
- **One app per name:** its processes are counted together, as a browser's are.
- **Opened:** an app that starts during the interview and has run for 5 s is reported with `APPLICATION_OPENED` and `details: {pid, name, publisher, start_time, already_running: false, background: true}`, at the time its first process started.
  - A shorter run isn't an app the candidate ran, and a process that shows its window in that time is an app with a window.
  - An app running at the start isn't announced: the start inventory lists it.
- **Closed:** when its last process exits, a minute's grace starts; a process of the same app returning within it (an updater, a helper restarting) keeps it running. Otherwise `APPLICATION_CLOSED` with `details: {name, already_running, background: true}` is sent, at the time the last process exited. When the interview ends, the pending closes are sent at once.
- **Bounded:** at most 300 background apps are followed per interview.
- **The start inventory** marks the interview's own processes (`interview_app: true`, only when true), so the server can leave them out.
- No window title and no path is sent with the events, as before.

### The server's list

- `GET /proctoring/{id}/applications` (ADR-0084) also returns the background apps, with `background: true`:
  - those in the start inventory (no window, a path outside the Windows directory, not the interview's own), one row per name, already running;
  - those from the background events, matched by name and never mixed with the windowed rows.
- An app that is also in the main list (it had a window, was blocked or was switched to) isn't repeated as a background app.
- `still_open` on a background row means it was still running at the end.

### The recruiter's page

- Evaluation → Proctoring → Applications shows two tables:
  - **Apps with a window** (as before);
  - **Background apps:** name, publisher, started (or "Already running"), stopped (or "Still running"), and how long it ran. A time plays the conversation from there.

## Consequences

- **The owner can test with Docker and VS Code open,** on the installed .exe too, against the local (development) server. A production server can't be made lenient.
- **More records per interview:** about one opened and one closed event per program that starts and stops, at most 300 apps. They are INFO records outside every count, like ADR-0084's.
- **A background app's name is all the recruiter sees.** Two different programs with the same executable name are one row.
- **Not here:** a list of background apps the organisation allows (they're recorded, not judged); the blocked-app rules still apply to every process (ADR-0046).
