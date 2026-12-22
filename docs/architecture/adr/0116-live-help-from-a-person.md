# ADR-0116: A candidate can ask a person for help, and the interview waits

- **Status:** Accepted (C9, audit item Q69); amends ADR-0104 (the Help window)
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: a candidate in trouble could only read a support address and write an email from another device, while the interview's clock ran.

## Context

- An interview is one attempt with one reconnect (C8-9). A candidate whose sound fails in the middle has minutes, not a working day.
- The desktop app holds the whole screen and lets nothing else run, so help has to be in the app itself.
- Recruiters work in other tabs and programs. Nothing in the web app told them anything until they looked.
- Somebody who asks for help must not be judged for it, and must not use it to win time to think.

## Decision

1. **"Ask for help" is in the Help window of every screen of the desktop app,** from the moment the interview's window opens. The candidate chooses what it is about (sound, camera, computer, the interview, something else) and may add a few words.
2. **The hiring team is told at once, twice.**
   - Every page of the recruiter app shows a bar with who, for which job, about what and since when, within five seconds, and puts the count in the browser tab's title.
   - One email goes to everybody who works on the interview (else to the administrators) and to the organisation's support address. It doesn't say what the candidate wrote.
3. **A short conversation.** The candidate sees whether they were told, have seen it, or answered, and who answered. The recruiter has ready answers, "5 more minutes" and "Mark as solved". If nobody answers within two minutes (`HV_HELP_ANSWER_SECONDS`), the candidate is shown the support address as well.
4. **A running interview waits.** Its clock stops and the question stays open. The interviewer says once that it will wait, asks nothing, and takes nothing that is said for an answer. The candidate goes on with a button or by saying so; the time comes back, and the question is asked again.
5. **It waits ten minutes in all.** Somebody of the team who is helping can add five at a time, up to half an hour in all. After that the interview goes on by itself, and the conversation stays open.
6. **It never counts against the candidate.** No score, report or proctoring rule reads it. The camera, the recording and the monitoring go on during the wait, as in any other minute, and the history says when the interview waited and for how long.
7. **Polling, not a socket.** The app reads an open request every four seconds and the web app reads its list every five. Both are one indexed query. These reads are marked as the page's own (`X-Hirevion-Background`), and don't count as somebody using the app: an unattended browser is still signed out after 30 minutes.

## Consequences

- **A person has to be there.** The product tells them quickly; it can't make them answer. Without anybody, the candidate has the support address and an interview that goes on after ten minutes.
- A restart of the app during help still uses up the one reconnect, and must happen within two minutes. The ready answer about restarting says so.
- Conversations are kept for 180 days (retention class `help_messages`), are part of the candidate's data export, and are deleted with the candidate.
- The candidate types here. That isn't an exception to "answers are spoken" (ADR-0104): nothing typed here is an answer.
- The notification centre (Q115) uses the same bar and the same marked reads.

## Alternatives considered

- **A voice call with the recruiter.** It fails exactly when the sound does, and it needs a second person in a room that is being recorded for assessment.
- **A chat vendor's widget.** It would send candidates' data to one more company and put a browser window into the interview.
- **Leaving the clock running and giving the time back later.** The candidate would watch it run while they wait, and somebody would have to remember to give it back.
- **Asking the AI interviewer for help.** It already explains, repeats and waits. It can't look at a cable.
