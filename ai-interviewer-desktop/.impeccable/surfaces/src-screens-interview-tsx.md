---
version: 1
slug: "src-screens-interview-tsx"
primary_target: "src/screens/interview.tsx"
related_targets: ["src/screens/interview-stage.tsx"]
---

## Scope

The candidate app's live interview (`InterviewScreen` and `InterviewStage`) and its end confirmation. Visitor mode: **Operate**.

## Audience, task, constraints

- **Who:** a nervous candidate, alone, on a Windows laptop, taking a recorded interview they get once.
- **The task:** hear and read the question, answer it aloud, write code when asked, watch the time.
- **States:** connecting, interviewer speaking, listening, candidate speaking, thinking, reconnecting, voice lost and retrying, voice stopped, coding, coding while reconnecting, phone missing, services failing, low time (5 and 2 minutes), notices, ending. All are in the gallery (`#/gallery?state=…`).
- **Constraints:** CSS keyframes only, no styles in scripts (the CSP), light and dark, reduced motion, more contrast and forced colours.

## Direction contract (product owner, 2026-12-22; ADR-0104)

THESIS: A workplace tool in which the question is the page. It refuses the picture of an AI: no orb, no glow, no wave.

OWN-WORLD: Flat white for reading, grey beside it, hairlines between. IBM Plex. One deep blue for who is speaking and what can be pressed. DESIGN.md has the values.

FIRST VIEWPORT: The bar: mark, job and company, Help, time left, an outlined End interview. The question high on the left, the largest words on the screen. Both voices along the bottom, each with a meter, a state and its newest words. On the right, both cameras and a list of what is running, in words.

CODING: The question on top, the code area in the room left, both voices on one row below. The candidate explains aloud as they write.

FORM: pinned by the owner: the question leads (2026-12-18), voice only, enterprise-grade (2026-12-22).

## Open decisions

None. The server's `remaining_seconds` drives the clock; a value within 2 s of the local one is ignored, so it never jumps.
