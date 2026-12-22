# ADR-0104: Every answer is spoken, and the desktop looks like a workplace tool

- **Status:** Accepted (C8-43); supersedes ADR-0041 (the design notes pad) and the look of ADR-0052, ADR-0071 and ADR-0103; amends ADR-0030 (the text-answer mode), ADR-0032 (the typed-answers accommodation), ADR-0033 (the coding review also reads what was said) and ADR-0044 (the order of the preparation)
- **Date:** 2026-12-22
- **Sub-project:** C8-43 (the UI/UX review of 2026-12-18, desktop part 2 of 2)
- **Request:** the product owner, 2026-12-22:
  - "The candidate only answers the interviewer's question with voice only … Remove that completely from the codebase, also from the features."
  - "The coding question will be answered orally as well as through the coding area."
  - "It is looking like a sloppy, AI-generated font, AI-generated icons, and an AI voice bubble … I want professional and modern UI icons, and everything should be professional, like an enterprise-grade-level application."
- **Review:** [docs/reviews/2026-12-22-desktop-brutal-review.md](../../reviews/2026-12-22-desktop-brutal-review.md).

## Context

- An interview could be answered in writing in three ways: the text-answer accommodation (PRD §90's `POST /answer`), a typed fallback when the voice failed, and a notes pad for design questions (ADR-0041). Each needed its own screens, states and rules in the desktop, the engine, the agent and the evaluation.
- What a candidate said while writing code was transcribed but never reached the reviewer of that code.
- When the voice connection was lost, the screen said "reconnecting" for ever, with the typed box as the only way on.
- The desktop had the marks of a generated interface: a glowing gradient sphere, a gradient waveform logo, blue-violet washes, glass cards, pills for everything and decorative waves.
- C8-43 was already due: the Terms after the app scan, a red warning before any explanation, a watermark on the candidate's own picture, no help, and an ending that said nothing.

## Decision

1. **Answers are spoken. A coding question's code is the only thing typed.**
   - Removed: `POST /interviews/{id}/answer`, `GET /interviews/{id}/workspace/{question_id}`, `answer_mode`, the engine's text mode, the `text_answers` accommodation, the `whiteboard` workspace and notes pad, and their desktop screens.
   - Migration 0045 takes `text_answers` and `answer_mode` out of saved requests, policies and events. It can't be reversed: which interviews had them is not kept.
   - Interviews already taken stay readable: the evaluation, the reports and the timeline still read saved notes and typed answers. The `mode` columns keep their two values for those rows.
2. **A coding question is answered aloud and in the code area.** The interviewer keeps listening while the candidate writes and says so. What they say goes to the coding review as `explanation` (prompt `evaluation-coding-v2`): it can support any criterion it explains, but what was said and not written is never credited as correctness, and silence is never a fault.
3. **A lost voice has a way back, and no typed way round it.** The recording and monitoring go on, the app rejoins by itself with growing waits, and "Try again" is always there. When the one reconnect is spent, the interview ends on the last screen.
4. **The look is a workplace tool, not an AI product.**
   - Flat white and grey panes that meet at hairlines, edge to edge. No gradient, glow, glass, floating card or pill.
   - IBM Plex Sans and Mono (SIL OFL 1.1), bundled as two font packages: the only new dependencies, and no request leaves the computer.
   - Microsoft's Fluent System Icons (MIT), the set Windows 11 uses. Only the drawings in use are copied, into `src/ui/icons.tsx`.
   - One deep blue for what can be pressed and who is speaking. Solid red only in the confirmation that ends the interview.
   - The orb is gone. Each voice has a row: a small meter that moves with the real sound, the name, the state in words, and the newest words.
   - The mark is a flat "H", in the app and as its Windows icon.
5. **Words and trust (the review's D6 to D9).**
   - The Terms come first, before anything looks at the camera, the microphone or the running apps. The page lists the rules in a neutral voice, everything that is recorded, and how long it is kept (`kept_days` in the briefing, from the organisation's retention policy).
   - No mark on the candidate's own picture. The look-away reminder comes at 10 s, with the server's rule, not at 3 s.
   - "Need an adjustment?" is on the interview's card, before any step.
   - Help is in the bar of every screen, with the company's support address. Sign-in has "Forgot your password?" and what to have ready.
   - The last screen names the candidate, the job and the company, and says what happens next and who decides.

## Consequences

- **A candidate who can't speak has no way to take the interview.** The text mode was the accommodation for that, and the owner removed it. A company has to interview them another way; the policies no longer offer typed answers. PRD §90's endpoint is recorded as removed in the master plan.
- A failed microphone or speech service can no longer be worked around by typing.
- The recruiter web app keeps its own waveform mark and look until C8-44 or later, so the two apps don't share a logo for now.
- The font files add to the installer's size.
- **Not built or run here:** this PC lacks the C++ build tools (B5). The Rust stub's changes are formatted but not compiled, and the desktop e2e, rewritten for the new order, has only had its syntax checked. Both wait for the final gate.
