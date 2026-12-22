# ADR-0111: A list of known interview tools, and every window that hides is reported

- **Status:** Accepted (C9, audit item Q117); amends ADR-0032 (the policy's application rules)
- **Date:** 2026-12-22
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: known interview-overlay and hidden-assistant tools weren't in the application catalogue, and nothing proved that a window hidden from screen recording is found.

## Context

- Several products put answers on the candidate's screen in a window that screen recordings can't see. Their pages say how: the window is excluded from capture, lies on top, lets clicks through, and has no taskbar button.
- The desktop already looked for windows excluded from capture. It ignored one its program had cloaked, never reported plain overlays (the contract had `UNEXPECTED_WINDOW`, and nothing sent it), and didn't say who published the program.
- Names change: some of these tools rename their own process. A list can only ever be part of the answer.

## Decision

1. **The list is data:** `hirevion_core/proctoring/known_tools.json`, 19 tools, versioned, each with the public page it was read on.
   - It is written from the makers' own pages and repositories. No tool was downloaded or run.
   - What no page says is `null`. A tool whose name is an everyday phrase has no rule and says why; the window checks are there for it.
   - Its rules join the pinned policy as blocked rules of the category `ai_assistant`, after the platform's and the organisation's own. A platform rule that is off stays off, and an allow rule of the organisation still wins. The policy records the list's version, so a later reader knows what the interview was judged by.
   - No migration: the list ships with the server, and every session that opens afterwards uses it.
2. **How a window behaves counts more than its name.** The monitor reads each window's capture exclusion, whether it is on top, layered, click-through or without a taskbar button, and who cloaked it.
   - `CAPTURE_EXCLUDED_WINDOW` also covers a window its own program has cloaked. One that Windows has cloaked (another virtual desktop, a suspended app) is left alone.
   - `UNEXPECTED_WINDOW` is sent for a window on top that also hides (lets clicks through, or has no taskbar button), unless it belongs to one of Windows' own programs. It is recorded as information, because volume displays, chat heads and notes do this too.
   - Both name the process, its publisher (from a valid signature only) and what the window does.
3. **It is proved with a window of our own.** A test starts a separate program under another name that opens a tiny window excluded from capture, click-through and on top; the monitor must find it, name its process and report it within its interval. Two more do the same for a cloaked window and for one without a taskbar button. The windows close themselves.
4. **A detection is a signal for a person to review, never proof.** Nothing is ended and nobody is rejected by it. The wording says so wherever it is shown.

## Consequences

- The list ages. The runbook says how to add a tool; `checked_on` says when the pages were last read.
- **Not found:** a tool on another device (the third-eye camera is for that); one that draws inside another program's window; one that runs as part of Windows or hides its process with a driver. A program that removes its taskbar button through the shell shows no style to see, so it is found only if it hides in another way.
- A signed, ordinary program that hides its window from recordings, as some password managers do, is reported too. The reviewer sees its publisher.
