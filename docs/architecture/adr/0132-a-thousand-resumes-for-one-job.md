# ADR-0132: A thousand resumes for one job

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), questions 31 and 99
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".
- **Adds to:** [ADR-0015](0015-jobs-and-documents.md) (documents and their queue), [ADR-0009](0009-tenancy-and-data-foundations.md) (the outbox).
- **Measured in:** [docs/evals/2026-12-bulk-resumes.md](../../evals/2026-12-bulk-resumes.md), by `uv run hv load-resumes`.

## Context

- The upload took hundreds of files, but nobody had sent a thousand and looked at every one afterwards.
- A worker read one resume at a time and screened one at a time. Nearly all of that time is spent waiting for the AI vendor, so a thousand would have taken most of a working day.
- A vendor that was down, or that refused more calls for a minute, used up an event's five deliveries. The resume then ended as failed though nothing was wrong with it.
- The queue was one line. An organisation with one resume stood behind another's thousand.
- After each screening the ranking wrote every place again, one statement for each person.

## Decision

- **Several at a time.** One worker process reads up to `HV_DOCUMENTS_AT_ONCE` resumes and screens up to `HV_SCREENING_AT_ONCE` (4 each unless set, 32 at most).
- **A worker holds what it works on.** It renews its claim while it works. An event nobody has renewed for two minutes belongs to a worker that died, and another one takes it. Before, a claim had to be as long as the slowest resume.
- **A vendor's outage is waited out.** The worker keeps the event and asks again after 5, 15, 30, 60 and 120 seconds, each spread by a fifth. Only after that does the delivery count.
- **Organisations take turns.** Events for reading and screening leave the outbox a few at a time: at most 40 of each are out. A free place goes to the organisation with the least under way, and within it to the job with the least. All other events still go out at once.
- **The same thing isn't done twice at a time.** Two copies of one file in one process wait for each other, so the second costs nothing. One organisation's candidates are matched one after the other, so two resumes of one person don't become two people.
- **The ranking writes only the places that changed,** in one statement.
- **A resume stopped half-way goes on from there.** The document keeps the masked text once it is read, then the parse (`documents.reading`), until the resume is finished or fails. The first run of the check found why: a refused call for the vector made the worker pay for the whole reading again, for 76 resumes of 950.
- **Lists load only what they show.** A page of a hundred people used to fetch each one's whole parse, text and vector. The columns a list needs are named in one place (`models/listed.py`), and reading any other one there raises an error, so it can't creep back.
- **Loaded code is left out of garbage collection** (`hirevion_core/steady.py`). From time to time Python looks through every object it knows, and the whole process stands still meanwhile. The API holds half a million, nearly all of them code. So everybody's requests waited 0.2 to 0.3 s about every twenty seconds: with a hundred people on the ranking page, 95% came within 284 ms, not 200. After loading, the API and both agents now set those objects aside, and a full collection takes 20 to 60 ms. In the interviewer's process the same pause would be a hole in the voice.
- **The API prepares its routes and tables before it takes a request** (`hirevion_api/main.py`). FastAPI does so when a request first looks at a route, which held up everybody for about 2 s after each start.
- **The web app waits when it's asked to.** On "too many requests" and "try again later" an upload goes on by itself with the same key, so a file is never taken twice. Above twenty files the page shows how many are sent instead of a thousand rows, and it asks before it's closed while sending.
- **`hv load-resumes` is the check.** It has its own database, queue and file store, the real API and two real workers. It kills a worker during the reading and another during the ranking, lets another organisation send one resume meanwhile, and compares every number with what was sent.
- **The AI vendor is a stand-in there,** with a vendor's usual delays, a limit of calls a minute and failures. The report says so in its first lines.

## Consequences

- **The vendor's limit decides the speed.** Reading and ranking one resume takes about four calls. At 240 calls a minute the workers are idle most of the time, and more of them wouldn't help.
- **The monthly AI budget decides how many.** It's $50 for each organisation unless set (`HV_AI_MONTHLY_BUDGET_USD`). The report has the cost of one resume.
- **"Outbox stuck" means something else for these two topics.** Their events may wait for minutes with nothing wrong, so `platform_health()` counts from the last one handed out (migration 0055).
- **A dead worker's resumes wait two minutes.** That is how long a silent worker keeps what it had in hand, also when one of them is another organisation's only resume. The check kills a worker only after the other organisation has its answer, so that it measures the turns and not this.
- The virus scan was off in the measured run. ClamAV needs more memory than this computer had to spare.
- Four at a time need about four times 40 MB of memory in each worker.
- **Rejected:** one queue for each organisation (hundreds of streams to look at, nearly all empty); a priority for small uploads (a large one could wait forever); a separate ranking step that runs once at the end (the recruiter would see no order until then).
