# C8-29: the server decides open-app strictness, and every background app is recorded

- **Owner request (2026-12-07):** "if i close all the background apps docker and vs code also will close right ... for testing give me another option when i deploy it on server we can strictly test the background apps, but you need to record every background apps that are running during the interview."
- **Owner's answers:** "Build it now" (record every background app and show it on the Evaluation page) and "Server decides" (a development server lets the interview start with apps open; `HV_ENVIRONMENT=production` is always strict).
- **ADR:** ADR-0088 (amends ADR-0074 and ADR-0084).

## Decisions

### The server's open-apps policy

- **The setting:** `HV_INTERVIEW_OPEN_APPS` = `allow` | `close`, read by `OpenAppsSettings` (core, `interview_session/open_apps.py`, prefix `HV_`, with `environment`).
- **The rule (`open_apps_policy`):**
  1. `HV_ENVIRONMENT=production`: always `close`, whatever the setting says.
  2. Otherwise the setting, when set.
  3. Otherwise `allow` in `development` and `test`, `close` anywhere else (a staging server is strict unless told).
- **The briefing:** `Briefing.open_apps` and `BriefingResponse.open_apps` (`"close"` | `"allow"`). The route passes the policy into `briefing()`. The API client is regenerated; the contract `interview-session.md` gains the field.
- **What `allow` means:** the apps check still runs and lists the apps, but Start isn't held back by them ("Continue anyway (test server)"). Everything running is recorded as usual.

### The desktop follows the briefing

- `note_app_rules` keeps the briefing's `open_apps` beside the rules. `apps_closed` (the native Start check) lets Start through when it is `allow`.
- **Removed:** the debug-only `HV_DESKTOP_ALLOW_OPEN_APPS` switch (`allow_open_apps` in `state.rs`, `AppInfoView`, `AppInfo`), its test and its mentions. The installed release .exe follows the server too.
- **Web view:** `ChecksStep` takes `openApps` from the briefing (`prepare.tsx`); `continueAnyway(verdict, openApps)` offers "Continue anyway (test server)" when `allow`. Reconnect goes straight on when `allow`.
- **The stub backend's briefing** stays `close`.

### The desktop records background apps (`rules.rs`)

- **What counts:** a process outside the interview's own, with a path that isn't under the Windows directory (`X:\Windows\…`). Processes without a path (system, protected) are left out.
- **One app per name** (case-insensitive): its processes are counted together.
- **Opened:** the first process of an app that starts during the interview sends `APPLICATION_OPENED` with `{pid, name, publisher, start_time, already_running: false, background: true}`. Apps running at the start aren't announced: the inventory lists them.
- **Closed:** when an app's last process exits, a 60 s grace starts (checked in `tick`); a process of the same name returning within it cancels the close (helpers restart). Otherwise `APPLICATION_CLOSED {name, already_running, background: true}` is sent with the time of the last exit. `finish` sends the pending closes.
- **Bounded:** at most 300 apps are followed.
- **The inventory** marks the interview's own processes (`interview_app: true`), so the server can leave them out.
- The windowed tracking (C8-27) is unchanged.

### The server's fold (`proctoring/applications.py`)

- **Background runs:**
  - from the inventory: processes without a window, with a path outside the Windows directory, not the interview's own, one run per name, already running;
  - from `APPLICATION_OPENED`/`APPLICATION_CLOSED` with `background: true`, matched by name and never mixed with the windowed runs.
- **One list per app:** a background run whose name also has a windowed, blocked or switched-to run is left out (that app is in the main list).
- **`AppRun.background`** and `ApplicationRow.background` (API, regenerated client). `still_open` covers background runs that never closed.

### The web app (Evaluation → Proctoring)

- The apps section shows the windowed and blocked apps as today, then a separate **Background apps** group: name, publisher, opened (or "Already running"), closed (or "Still running"), and how long. Both locales.

## Steps (tests first)

1. **Core:** failing tests for `open_apps_policy` and the fold's background runs; then the code.
2. **API:** a failing briefing test (`open_apps` is `allow` in development, `close` in production) and an applications test (`background`); then the schemas, the routes and the regenerated client; the OpenAPI check.
3. **Desktop Rust:** failing tests for the background events (opened, not for apps at the start, grace and cancel, finish, Windows directory and no path left out, cap) and for the briefing's `open_apps` in the Start check; then the code. Remove the switch and its test.
4. **Desktop web view:** vitest for `continueAnyway` and the checks step; then the code and both locales.
5. **Web:** vitest for the Background apps group; then the code and both locales.
6. **Docs:** ADR-0088 and its README row; contracts `interview-session.md` and `proctoring.md`; ADR-0074's switch line points to ADR-0088; the local-dev runbook; `.env.example` (`HV_INTERVIEW_OPEN_APPS=`); STATUS and PENDING_TASKS (C8-29); memory.

## Verification

- `pytest` for the changed core and API tests; ruff and mypy on the changed packages; the OpenAPI check.
- `cargo fmt --check`, `cargo clippy -D warnings` and `cargo test` for `hv-event-queue` and the app crate.
- Desktop and web vitest for the changed files; tsc and biome.
- Live: a new desktop build against the local API (development): the check lists the apps and "Continue anyway (test server)" starts the interview; Evaluation → Proctoring shows the background apps.
