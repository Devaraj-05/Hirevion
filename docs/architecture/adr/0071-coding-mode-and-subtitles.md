# ADR-0071: Coding mode, subtitles and a clarification that keeps the question

- **Status:** Accepted (C8-14); its look superseded by ADR-0104
- **Date:** 2026-12-02
- **Sub-project:** C8-14 (the owner's review of 2026-12-02, part 1 of 4)
- **Request:** the product owner, 2026-12-02, after a spoken interview on the desktop app:
  - "the left side coding panel should be display only at the time of the coding";
  - "When Coding Panel is displayed in the left side, bot will only Read the Question … it will not take any users requests";
  - "bot speaking should be display like sub titles … no more scrolling in the ui".
- **Design:** `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md`.
- **Plan:** `docs/superpowers/plans/2026-12-02-c8-14-coding-mode-and-subtitles.md`.
- **Supersedes:** ADR-0052's always-on coding column and scrolling two-voice transcript.

## Context

Interview `01a2369b-…` (45 minutes, coding on):
- **The coding question closed after 2 of its 10 minutes, with the code half-written.**
  - The candidate asked "Can you tell me the answer?" and the manipulation guard answered.
  - Then the candidate said "I'm initialising seen as an empty dict, is that right?". The live analysis took that as the answer to the coding question: off-topic, so the question closed and the interview moved on.
  - `Orchestrator.answer` had no coding branch.
- **"Could you clarify what is easy 11?"** was judged off-topic and closed its question too. The same turn carried "Please keep to the interview's rules": the catch-all reminder for `CAPTURE_EXCLUDED_WINDOW`, a critical event with no words of its own.
- **The screen** kept an empty "Coding question will appear here" card for the whole interview, and the transcript grew into a scrolling list.

## Decision

1. **Speech can't touch a coding question.** While a `coding` question is open:
   - `Orchestrator.answer` returns an empty turn: nothing is recorded, closed or said;
   - `needs_analysis` is false, so no model is called.
   
   Only `submit_code`, the question's time limit (the draft is kept, as before) or the interview's end closes it.
2. **The agent stops listening once it has read a coding question.**
   - `listening.listens(state)` is false when the open question's workspace is `code`.
   - `Speaker.say` plays the question without interruptions, waits for it to finish, then turns the session's audio input off.
   - Input comes back on with the next turn whose question isn't a coding question: after Submit, at the time limit, or on a reconnect's recap.
   - Design questions (`whiteboard`) are answered by voice with the notes pad, so the AI keeps listening for them.
3. **A clarification request repeats the question.**
   - `classify` has a `clarify` intent for short utterances ("clarify", "what do you mean", "I don't understand the question", "rephrase that").
   - The question is said again ("Sure, here it is again. …") and stays open.
   - Long answers that mention clarifying are still answers.
4. **Every event that can be critical has its own reminder.**
   - `phrasing.proctor_reminder` covers every event that can reach critical under the default rules (fixed, tiers, escalation, and the blocked-process and display special cases), by its nudge kind and by its lowercase event name.
   - A test walks the rules so a new critical event can't fall back to the catch-all.
5. **The screen has three layouts** (`layoutOf`, `data-layout` on the grid):
   - `talk`: the interviewer and the cameras, with no coding card;
   - `notes`: the design notes pad, the interviewer and the cameras;
   - `code`: the coding console in the interviewer's place, and the cameras. The interviewer's card stays mounted but hidden, so its audio meter keeps working. The card's header says "The interviewer is waiting. Press Submit when you're done."
6. **Subtitles, not a transcript.**
   - Two rows under the orb. The AI's latest turn (at most 260 characters, about three lines) stays while the candidate answers. The candidate's words since (at most 180) clear when the AI speaks next.
   - Older words roll off the front; nothing scrolls. Interim words are lighter until final.
   - A polite live region reads the AI's final words.
   - `subtitles()` is a pure selector over the existing transcript store.

## Consequences

- A candidate can think aloud, ask or complain while coding: nothing is answered and nothing changes. Talking can't end the coding round.
- While the agent isn't listening, it can't detect a second voice (`ADDITIONAL_SPEAKER_DETECTED`). The cameras, the third eye and the screen are still watched. The microphone recording continues on the desktop, so a reviewer can still hear the room.
- Asking the AI a question during coding gets no reply. The question, its instructions and its countdown are on the coding card.
- The candidate can no longer scroll back through earlier turns on screen. The full transcript is still stored and shown to the recruiter.
