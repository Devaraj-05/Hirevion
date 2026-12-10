# ADR-0092: Rank only the resumes chosen; dialogs fit the window; each evidence line once

- **Status:** Accepted (C8-32, C8-33)
- **Date:** 2026-12-10
- **Amends:** ADR-0082 (the Ranking tab's "Rank [N] of M" and the Schedule dialog) and ADR-0016 (screening evidence).
- **Request (owner, 2026-12-10):**
  - "dont rank resumes automatically after uploading only rank when resumes selected and click on rank resumes"
  - "the interview scheduling pop up window is not responsive it is overflowing"
  - A console error in a candidate's ranking explanation: "Encountered two children with the same key, `Languages: Python, TypeScript, JavaScript, SQL, Java`".

## Context

- **Nothing ranked by itself:** the uploaded resumes stayed `parsed` until the Ranking tab's "Rank [N] of M" was pressed. But N defaulted to every unranked resume, so one press ranked them all.
- **Dialog overflow:** the shared `DialogContent` was centred with no height limit, so a tall dialog (Schedule with a coding question) ran off a laptop screen and hid its buttons.
- **Duplicate key:** one resume line ("Languages: Python, TypeScript, …") backs several skills, so a factor's evidence listed it once per skill, and React saw the same key twice.

## Decision

- **Choose, then rank (C8-33):**
  - The Ranking tab lists "N resumes not ranked yet" (`GET /api/v1/jobs/{id}/applications?stage=parsed`, a new `stage` filter), a page at a time (25, 50 or 100).
  - Each resume has a box, with "Choose every resume on this page".
  - Rank N resumes is disabled until some are chosen, and takes at most 500 at once, as the API does. It sends `application_ids`.
  - The run's progress, the finished message and the ranked list below are as before. The ranked list gains a visible heading.
  - The number control is gone; the API's `count` stays for other callers.
- **Dialogs fit the window (C8-32):** `DialogContent` (shared `@hirevion/ui`) is at most the window's height less 2 rem and scrolls inside, so every dialog's actions stay reachable, on the desktop app too. Its API is unchanged.
- **Each evidence line once (C8-32):**
  - The engine quotes a resume line once however many skills it backs (`_skill_quotes`).
  - The explanation sheet also shows each quote, strength and concern once, for results stored before this change.

## Consequences

- A recruiter decides exactly which resumes are read by the AI, and so what it costs.
- Applications ranked while others wait stay `screened`, with their rank, until none is waiting (unchanged from ADR-0016); they can be scheduled as before.
