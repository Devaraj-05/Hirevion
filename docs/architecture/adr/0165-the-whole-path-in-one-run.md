# ADR-0165: The whole path in one automated run

- **Status:** Accepted
- **Date:** 2026-12-30
- **Sub-project:** C9 (audit completion), question 45
- **Request:** the product audit's question 45: "An automated run covers the whole path in the real web app and the real desktop interface."

## Context

- Each part had its tests, and nothing walked from the first page to the last. The two tests that came nearest (`golden-path.spec.ts`, `interview-session.spec.ts`) began after the interview, took it with a simulator instead of the interview's screens, and opened addresses the redesign had removed. Nobody had noticed.
- The interview's screens run in two places: the Windows app, and a browser ([ADR-0164](0164-interviews-in-a-browser.md)). They are the same components, state and API calls; what differs is what Rust does on Windows (the recorder, the guard, the key in the TPM).

## Decision

### One command

- **`uv run hv whole-path`** starts everything on free ports, walks the path once and removes everything again, also after an error, Ctrl+C or a killed run. It needs Docker, no `.env` and no running stack, so the owner can run it beside their own.
- **The web app is the production build,** served by `next start` behind one address, as in production.
- **The interview is taken in the browser version.** It is the only one a test can drive by clicking on any PC without a signed installer, and it is the same interface. What only the Windows app does stays with that app's own tests and the [installed-app check](../../runbooks/desktop-signing.md).

### What is real and what isn't

- **Real:** the web app, the API and its workers, the interviewer, LiveKit, PostgreSQL, Valkey, the file store, every email, the containers that run the candidate's code, and the recording: made by the browser, uploaded in encrypted pieces, put together by ffmpeg, played again.
- **Made up:** the AI's answers (the `mock` profile, plus answers read out of the uploaded files), and the speech vendors (the stand-ins of `hv load-interviews`, see the [load-testing runbook](../../runbooks/load-testing.md)). A spoken answer is marked sound that goes through the browser's microphone, WebRTC and LiveKit. The stand-in recogniser reads each word out of the sound that arrived, so words that got lost are missing in the transcript, and the test sees it.
- **Not covered:** the interviewer's own voice in the recording (LiveKit's egress isn't started), real phones as a second camera, the quality of a real AI or a real voice, and an answer from the organisation's FAQ to a candidate's last question: the stand-in voice can't say one. The engine's and the API's tests cover that.

### How it walks

- **By clicking, as people do,** in one test with one step for each thing somebody does. No step calls the API or the database.
- **Four people, each with their own browser session.** Whatever their pages complain of (a console error, an exception, a failed or refused request) fails the step, unless the test says why it is expected.
- **The programs' logs are read at the end.** An error nobody saw on a page fails the run too.
- **No retries.** A run that passes the second time has found something.
- **The connection really drops.** The candidate reaches the media server through a relay the test holds; for the drop it closes every connection and takes no new one, while the browser loses every packet. The page has to say so, come back by itself, and lose nothing of the recording.
- **The interview ends by itself.** The test answers until the interviewer has said goodbye, however many questions that takes, and then waits until the page says that every piece of the recording has arrived.

### A slow PC

- **Limits follow a measured speed.** Before each long wait a fixed piece of work is timed; a busy PC gets up to five times the time. No step is skipped or shortened because of it.
- **Where the product itself gives up, the test does what the page tells a person to do.** Nobody waits longer than 25 seconds for their code to run; on a busy PC starting its container can take longer, the page says so, and the test presses the button again.
- **The API waits five seconds for Valkey in this run instead of a quarter of one.** Production refuses a sign-in when the limiter doesn't answer in time. With a browser, a build and four databases on four cores that happened now and then, and says nothing about the product. The limits themselves are unchanged.

### Who may do what with somebody else's interview

The run asked a colleague who is limited to their own jobs to score an interview, and they couldn't open it. The rule since then:

- **Being a reviewer opens that one interview for reading,** wherever its job is: the conversation, the recordings, the reports and, after their own scores are submitted, the AI's. They give their own scores and notes.
- **It opens nothing else.** The job and the candidate stay closed, and so does everything that settles something or lets more people in: changing a score, the candidate's feedback, the identity decision, judging an event, asking further people to score. Those answer 404, as any interview outside one's scope does, even if the reviewer has the permission on their own jobs.
- **The interview says so itself** (`reviewing_only`), and the page leaves those buttons out.
- **A new route is closed to reviewers unless it asks for them:** `assignment.get_interview` lets them in only with `reviewer_only`, and `scoped_interview(…, changes=True)` is for a route that changes something.

## Consequences

- `golden-path.spec.ts` and the first test of `interview-session.spec.ts` are gone: the new run does what they did, on the pages that exist, from the beginning.
- The run takes about ten minutes on a PC with four cores, half of it the interview itself, so it belongs to the end-of-build gate and before a release, not to every change.
- A renamed button breaks it. That is its purpose: the step's picture and the page in words are kept in `.ci-local/whole-path/pictures/`.
