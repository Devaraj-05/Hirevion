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
- **Not covered:** the interviewer's own voice in the recording (LiveKit's egress isn't started), real phones as a second camera, and the quality of a real AI or a real voice.

### How it walks

- **By clicking, as people do,** in one test with one step for each thing somebody does. No step calls the API or the database.
- **Four people, each with their own browser session.** Whatever their pages complain of (a console error, an exception, a failed or refused request) fails the step, unless the test says why it is expected.
- **The programs' logs are read at the end.** An error nobody saw on a page fails the run too.
- **No retries.** A run that passes the second time has found something.

### A slow PC

- **Limits follow a measured speed.** Before each long wait a fixed piece of work is timed; a busy PC gets up to five times the time. No step is skipped or shortened because of it.
- **The API waits five seconds for Valkey in this run instead of a quarter of one.** Production refuses a sign-in when the limiter doesn't answer in time. With a browser, a build and four databases on four cores that happened now and then, and says nothing about the product. The limits themselves are unchanged.

## Consequences

- `golden-path.spec.ts` and the first test of `interview-session.spec.ts` are gone: the new run does what they did, on the pages that exist, from the beginning.
- The run takes about a quarter of an hour, most of it the interview itself, so it belongs to the end-of-build gate and before a release, not to every change.
- A renamed button breaks it. That is its purpose: the step's picture and the page in words are kept in `.ci-local/whole-path/pictures/`.
