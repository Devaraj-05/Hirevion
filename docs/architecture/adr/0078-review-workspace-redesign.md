# ADR-0078: The review workspace, redesigned

- **Status:** Accepted (C8-21); amends ADR-0023's layout of the review workspace
- **Date:** 2026-12-05
- **Sub-project:** C8-21 (the owner's request of 2026-12-04)
- **Request:** the product owner: "The 'open the review workspace' page is totally messy and sloppy. Check that page and make a clean and modern design (apple-design)."
- **The owner's choice:** wireframe 1 of the design was approved.
- **Design:** `docs/superpowers/specs/2026-12-04-c8-20-look-away-pictures-and-review-design.md`.

## Decision

1. **The summary sits on top.** Under the header (the candidate, the job, the two report links), the interview summary (ADR-0076) shows:
   - the AI's score and its band;
   - integrity in words, with its counts;
   - the interview's length and the questions answered.
2. **One large player.**
   - **One recording on a dark 16:9 stage.** A switch above it picks which. The camera opens first when it plays, else the first recording that plays.
   - **Every file stays mounted and in step.** A hidden recording keeps playing, so a switch shows the same moment from another source. The sync rules (leader, drift, gaps) are unchanged.
   - **Plain states.** An audio recording shows "Audio only". A recording that isn't ready says it is being put together, and no longer shows its raw status code.
   - **The controls:** a round play button, the position slider and the time.
3. **The transcript sits under the player**, following it as before.
4. **Tabs below the transcript.**
   - **Evaluation:** the evaluation card and the scores.
   - **Integrity:** the proctoring events, for readers who may see them.
   - **Code:** the coding report.
   - **Candidate release:** the candidate's report, for readers who may see it.
5. **The decision panel stays in view.** On wide screens it is sticky and scrolls on its own. It holds:
   - the hiring status and the recommendation;
   - notes at the moment being watched;
   - the screening result;
   - the PDF exports (PRD §71's "export reports" stays).
   
   In the narrow panel each rating's label sits beside its select (a container query).
6. **Events are grouped by kind.** Each kind shows:
   - its worst severity;
   - how many times it happened;
   - its occurrences in time order, each with its moment, outcome, evidence count and review.
   
   The first three of each kind show, and the rest show on request. Paging past the first page of events stays.

## Consequences

- A reviewer watches, reads and decides without scrolling between distant cards. Twelve identical "blocked application" events are one block, not twelve rows.
- Nothing a reader could do before is gone: every panel, permission check and export is kept, just arranged differently.
- Recordings need ffmpeg to be assembled (ADR-0072). Without it, the player offers the parts that play, such as the conversation audio.
