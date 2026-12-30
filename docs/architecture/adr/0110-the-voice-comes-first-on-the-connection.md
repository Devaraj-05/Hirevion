# ADR-0110: The voice comes first on the connection, and no footage is lost to it

- **Status:** Accepted (C9, audit items Q17, Q18, Q19, Q21, Q129 and Q136); amends ADR-0006 (the uploader and its numbering) and ADR-0007 (how camera and microphone segments are numbered)
- **Date:** 2026-12-22
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22, whose items on the network, the recordings' upload and the computer's requirements were found half built.

## Context

- The invitation email, the portal and the desktop's check each had their own numbers for what a computer and a connection need.
- The network check timed one request and asked the browser what it thought of the connection. It never sent sound, so a network that blocks WebRTC passed it and failed in the interview.
- The recordings and the interviewer's voice share one connection. The uploader had a bandwidth limiter that nothing called, so a segment could fill the connection while somebody was speaking.
- When the voice dropped for a few seconds, the interviewer didn't know, and went on as if the candidate had heard it.
- A recorder that started again in the same interview counted its segments from 0 again. That happened after an app restart, for the screen too, and also without one: when the voice is lost and the app joins again, the camera and the microphone are recorded anew.
  - In the same app the segment store refused the new footage (`Conflict`), because the number was in use, and it was dropped.
  - When the store no longer knew the number, the server answered `409 segment-acknowledged`, and the uploader took that to mean the new footage had arrived, and deleted it. Nobody was told.

## Decision

1. **One file says what a computer needs:** `hirevion_core/interviews/computer_requirements.json`, with the reason for each number. The email and the portal print it. The desktop's checks (TypeScript and Rust) repeat the numbers, because the app must work before it has reached a server, and their tests read the file and fail when they differ.
   - Upload: 5 Mbps at least, 10 recommended. The recordings are 2.5 Mbps, 3.7 while the screen is busy, and the call up to 0.8 more.
2. **The network check measures, in about ten seconds:** six round trips; a timed upload of random bytes to our own API, which counts and drops them; then a test tone through a LiveKit room of its own and back.
   - Two routes were added: `POST /interviews/{id}/network-check/upload` and `.../room` ([interview-session.md](../../api/contracts/interview-session.md)). They need the interview's session, are limited per interview and per address, and store nothing.
   - **It holds a candidate back only when a conversation couldn't work:** the service can't be reached, no sound comes back, under 0.2 Mbps, a round trip over a second, or 30% lost. Anything between that and the recommended is a warning in plain words, because the recording can finish after the interview.
   - A media server that is down on our side is our fault, not the candidate's: a warning.
   - The desktop sends a slow connection to the server as `pass`, with the figures in `value`. The server's rule is that a mandatory check must be `pass`, and changing what a warning means for every check would have been wider than this.
3. **The recordings give way to the voice.** The limit starts at 60% of the measured upload, less 130 kbps for the voice and 660 for the live video.
   - It is judged every two seconds from WebRTC's own figures. When the voice suffers (5% lost, or a round trip of 400 ms and three times the line's usual, or LiveKit calls the connection poor, or the interviewer's voice stops arriving), it halves at once. After ten healthy seconds it rises by 5% every five.
   - It never falls below 64 to 250 kbps (5% of the line): a recording that stops for good would fill the disk.
   - Uploads left from an earlier interview share the same limit, and stop while the check measures. When the interview ends the limit is lifted.
   - A restarted app hasn't measured anything and takes the line to be 5 Mbps.
   - The voice has WebRTC's high priority. The live video is the first to give way, and the last to come back: 40%, then 15%. It is capped at 500 kbps at 15 frames with a 180p layer, where LiveKit's default was 1.7 Mbps. It is for a person looking in; the recording is the evidence and keeps its quality.
4. **A gap in the voice is told.** The desktop watches the interviewer's packets. When none arrive for 1.5 s while the interviewer speaks, or the connection had to be made again, it sends `hv.control` `{ "action": "audio_gap", "seconds": 4.2 }` once, when the gap is over. The candidate reads that the sound dropped and that what was missed will be said again.
5. **A segment's number is never used twice.**
   - A recording that starts again continues after the highest number the segment store has seen for that track, uploaded and deleted segments included. *(Changed 2026-12-30: at first it also skipped a number for each ten-second window that passed, and the camera and the microphone shared one number. A track that was a segment behind then skipped one that never existed, and the server reported it as lost. Now each track goes on after its own numbers, none is skipped, and the server finds the time nothing was recorded from the segments' own times.)*
   - A number belongs to a segment only if the bytes match. On `409 segment-acknowledged`, and for the numbers in the recovery listing, the uploader acknowledges the server's segment again with its own hash. Only when the server confirms is the local copy deleted. If not, the footage gets a new number and is uploaded.
   - The server needed no change: it compares the hash before it looks at the state.
   - A background upload of the same interview ends before its recording starts again; it would otherwise have deleted the interview's key when it was done.
   - LiveKit's own short reconnects were never affected: the recorders keep running and counting through them.
6. **A slow connection can be tried on a desk:** [tools/netcheck](../../../tools/netcheck/README.md) sends a synthetic voice through a real LiveKit server over connections made bad with `tc netem`, with uploads beside it, and scores what is heard. The results are in its README.

## Consequences

- An interview on a slow line uploads much of its recording afterwards. "You can close the app" comes later there.
- The live picture is softer than before for a recruiter who watches on a good line.
- The check takes about ten seconds instead of one.
- The interviewer has to act on `audio_gap`; an agent that doesn't know it ignores it.
- Footage that an older version had already stored under a used number is uploaded under a new one. The assembler joins by number, so that piece plays after the others; its own time in the timeline is right.
- **Not measured:** a real mobile network. The figures come from `netem` in Docker on one computer.
