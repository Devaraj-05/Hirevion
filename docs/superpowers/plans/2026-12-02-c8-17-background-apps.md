# C8-17 Background apps: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- No app names are shown to the candidate: one warning, "Close all background apps before you start".
- The interview doesn't start while any app the check finds is still running: blocked, background or open. The native start command enforces this too, so it isn't only the screen.
- A debug-build-only switch lets the owner keep testing with VS Code and Docker open.

**Architecture:**
- **Webview:** `appsVerdict` gives "close" for any app found and "advise" only for a failed look; the app list disappears from the check and from the reconnect screen.
- **Native:** `AppState` remembers each interview's app rules from its briefing. `interview_request(Start)` scans again first (two tries on a failure) and refuses with `apps-open` when anything runs, unless the debug-only `HV_DESKTOP_ALLOW_OPEN_APPS=1` switch is on.
- **The switch:** `AppInfo.allow_open_apps` tells the check to offer "Continue anyway (test build)".
- **The stub** models a candidate closing apps over three looks, so the e2e walks it.

**Spec:** `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md`, section C8-17. The owner tests it live at the end of the build.

## Global Constraints

- **Unchanged:** interviews without app rules (processes not checked by their level) aren't scanned, as today. The startup process inventory still reaches the recruiter.
- **Tests and checks:** TDD; only touched suites; biome, tsc, clippy, fmt clean; strings in both locales.
- **Commits:** as Devaraj-05, no attribution, never `--no-verify`.

## Tasks

1. **`appsVerdict`** (`src/checks/apps.ts`, `apps.test.ts`)
   - Blocked, background or open → `close` (supersedes ADR-0046's "a service never holds Start back"); failed → `advise`; none or not checked → `clear`.
   - `continueAnyway(verdict, allowOpenApps)` is true only for `close` with the test switch.
2. **Native**
   - **Functions (`crates/event-queue/src/close.rs`, `src/app/state.rs`, tested):**
     - `holds_start(&AppsToClose) -> bool`;
     - `allow_open_apps(debug: bool, value: Option<&str>) -> bool`: false in release whatever the variable says.
   - **App state:**
     - `AppInfoView.allow_open_apps`;
     - `AppState.app_rules` (interview id → `AppRules`), noted from the briefing's `app_rules`.
   - **Start:** `interview_request` with `Start` runs `apps_check(state, id)` first. The scan is shared with the `apps_to_close` command; a failure gets a second try; after two failures Start is allowed.
   - **Stub:** look 1 ChatGPT (blocked) + AnyDesk (background) + Chrome (open), look 2 AnyDesk + Chrome, look 3 on nothing.
3. **Webview**
   - **The check (`checks-step.tsx`):**
     - one title and lead, no `AppList`;
     - a failed look rescans once by itself;
     - "Continue anyway (test build)" when `allow_open_apps`.
   - **The preparation screen:** `apps-open` is added to `START_ERRORS`, with words.
   - **The reconnect screen:** the warning without names, and `apps-open` in its errors.
   - **Strings:** both locales.
4. **e2e:** the check shows the warning and no app names; Check again until the step is done (the stub closes apps by the third look); then the steps as before.
5. **Records:** ADR-0074 (amends ADR-0046), STATUS, PENDING item 17 (its live test still open, at the end of the build); commit, push, fast-forward main.
