# ADR-0074: No start with background apps

- **Status:** Accepted (C8-17); amends ADR-0046
- **Date:** 2026-12-03
- **Sub-project:** C8-17 (the owner's review of 2026-12-02, part 4 of 4)
- **Request:** the product owner, 2026-12-02:
  - "dont show any background apps to the candidate, just show a warning like close all the background apps before you start";
  - "if he wants to start with background apps dont start the interview at all … implement this functionality but we test it later at the end not now … closing vs code docker gonna be headache for me".
- **Design:** `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md`.
- **Plan:** `docs/superpowers/plans/2026-12-02-c8-17-background-apps.md`.

## Context

ADR-0046's check before Start:
- listed every app by name;
- held Start back only for a blocked app showing a window;
- let the candidate continue past blocked services ("background", which they may not be able to stop) and other open apps.

Nothing outside the page enforced it.

## Decision

1. **Every app the look finds holds Start back:** blocked apps, background apps the policy blocks, and other open apps.
   - `appsVerdict` says `close` for any of them.
   - The look is unchanged: the interview's own app is excluded, and system processes aren't "open apps".
2. **No names.**
   - The check says "Close all background apps before you start" and "Close every other app, including the ones running in the background, then press Check again. The interview can't start while they're running." Its only button is Check again.
   - The reconnect screen says "Close all background apps, then rejoin."
   - The recruiter still gets the full process inventory at the start (`PROCESS_INVENTORY`, ADR-0046) and the monitor's reports during the interview.
3. **Native code enforces it.**
   - `AppState` keeps each interview's `app_rules` from its briefing.
   - `interview_request(Start)` looks at the running apps again (`scan_apps`, shared with the check) and refuses with `apps-open` when any app runs. The preparation and reconnect screens show the words above.
   - Interviews whose level doesn't check processes have no rules and aren't looked at, as before.
4. **A failed look:**
   - The check looks once more by itself. If it fails again, the candidate is asked to close apps themselves and may go on.
   - At Start, two failed looks let the interview start, since a failed look isn't an open app; the inventory and the monitor still report.
5. **The test build's switch** (replaced by ADR-0088, C8-29: the server's `open_apps` decides, and production is always strict):
   - In a debug build only, `HV_DESKTOP_ALLOW_OPEN_APPS=1` shows "Continue anyway (test build)" and lets Start through (`allow_open_apps`, false in release whatever the variable says, tested).
   - It exists so the owner can keep testing with VS Code and Docker open; the owner tests the rule itself at the end of the build.
6. **The e2e stub** models a candidate closing apps:
   - the first look finds a blocked app, a background one and an open one;
   - the second finds the last two;
   - from the third on, nothing.

## Consequences

- A candidate can't start, or rejoin, with other apps running, whatever the page does.
- **The cost of the owner's rule:** a blocked service that the candidate can't stop without administrator rights (ADR-0046's reason for letting it pass) now keeps them from starting. They need to quit it from the system tray or Task Manager, or ask the recruiter.
- The candidate no longer sees which app is the problem. "Close everything" is the instruction.
