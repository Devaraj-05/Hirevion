# ADR-0166: An interview waits for its interviewer, and its clock with it

- **Status:** Accepted
- **Date:** 2026-12-30
- **Sub-project:** C9 (audit completion), question 154 (how many interviews can run at once)
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".

## Context

- When an interview starts, the API asks LiveKit to send the interviewer (a dispatch). LiveKit offers the job to the agents that have a free place at that moment.
- When every agent is full, LiveKit gives the job to nobody and never looks at it again, not even when a place comes free seconds later. Tried against a real LiveKit server on 2026-12-30: a worker that came after the dispatch got nothing in 20 seconds, and got the job as soon as it was sent again.
- So the interview after the last free place had no interviewer, for good. Nobody was told, the candidate's time ran, and at zero the app submitted an interview without one answer. Under the one-attempt rule that was the candidate's only attempt.
- The same happened when an agent crashed and no other had a free place.

## Decision

- **Every interview that is sent an interviewer is looked at 10 seconds later** (`interview_session/agent_watch.py`, in the worker). Until one has come, it is sent again every 10 seconds, in place of the dispatches nobody took. Nothing is sent while LiveKit shows that an agent has accepted the job.
- **The clock stands still meanwhile**, counted from the moment the interviewer was sent, and goes on when one comes. That holds after a crash and when the candidate's line drops during the wait.
- **The candidate is told:** the state's `interviewer_away`. The interviewer normally sends the state every few seconds; when the app has heard nothing for 10 seconds it asks the server. It then says that the interviewer will come and that the time hasn't started, or that their line dropped and the clock is stopped. The app's own countdown stops too.
- **The list is in Valkey** (`hv:agents:wanted`), so any worker can do the work, and each takes an interview out before looking at it.
- **The history says it once:** the event `agent.awaited`.

## Consequences

- An interview can start later than planned, by as long as all places are taken. How many places to run is in `docs/runbooks/load-testing.md`, "How large must it be?".
- It waits as long as the candidate stays. Somebody who gives up and leaves uses their one reconnection, as with any other departure.
- A second agent can come when the first takes longer than 10 seconds to show itself. It finds the first one's key, waits 12 seconds and leaves.
- A deployment without the worker process has the old behaviour. `hv up` and the cloud templates run it.
- Kubernetes adds agents by processor use, not by places taken, so it may not add one while interviews wait. The minimum number of agents has to cover the busiest hour until that is changed.

## Alternatives

- **Refusing to start when all places are taken.** The API can't know that reliably, and a place often comes free within a minute.
- **The app starting the interview again.** Under the one-attempt rule a second start is counted, and a closed app would leave the interview waiting.
- **Letting agents take more than they can carry.** Then every interview on that agent becomes slow, not only the newest.
