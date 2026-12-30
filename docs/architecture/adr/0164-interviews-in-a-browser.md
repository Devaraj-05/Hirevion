# ADR-0164: Interviews in a browser, for a candidate on a Mac or Linux

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 132
- **Wire format:** [candidate-auth.md](../../api/contracts/candidate-auth.md) "From a browser", [interview-session.md](../../api/contracts/interview-session.md), [proctoring.md](../../api/contracts/proctoring.md), [recordings.md](../../api/contracts/recordings.md)

## Context

- The interview needs the app for Windows. A candidate with a Mac or a Linux computer had to borrow one, or lost the interview.
- A page sees far less than the app: no running programs, no hidden windows, not whether the software was changed. An interview in a browser is watched less, and whoever reads the result must know it.
- The interview's screens are a React app already. Only what is behind its commands is Windows' (`src/native/commands.ts`).

## Decision

**The rule is the server's.**

- Off until an organisation allows it (`candidate_access.browser_interviews`). Then a recruiter chooses it for one interview at a time, when scheduling or until the interview starts. `interviews.policy.browser` pins the choice; switching the organisation's setting off later keeps what candidates were promised.
- **A browser is a kind of client of its own.** Which one it is comes from the route it signed in at, not from what it says, and stays with its device key and in its tokens. It is refused (`browser-not-allowed`) at sign-in, for the session token and at the start of an interview that needs the app. A browser that calls the app's routes instead meets the app check (ADR-0115), which production requires.
- **What wasn't checked is written down by the server** when the interview starts (`interview_sessions.not_checked`): running apps, hidden windows, app integrity, remote session, virtual machine, virtual devices, and the number of screens or the whole-screen share where the browser doesn't tell. The evaluation page and the report say "Not checked in a browser" for each. It is never shown as passed, and never counts against the candidate.

**One set of screens, two builds.** `vite.browser.config.ts` builds the same screens with a second implementation behind the commands (`src/browser/`), put in place of `@tauri-apps/api` by alias. Nothing of Tauri is in the browser's files and nothing of `src/browser` is in the app; tests hold both sides to the same command names and routes.

**Where the tokens are.** The threat is a script that gets into the page, or somebody who copies the browser's files.

- The refresh token is only in an `HttpOnly`, `Secure`, `SameSite=Strict` `__Host-` cookie, held to the candidate host's `Origin` and a double-submitted CSRF token as in the portal (ADR-0022). No script can read it.
- Access and session tokens are in memory only and gone with the tab. Nothing is in `localStorage`.
- Every token is bound (DPoP) to a P-256 key made by WebCrypto that can't be exported and lives in IndexedDB. A stolen cookie without that key is worth nothing. The key also is what makes a reload the same device, so the one reconnect (ADR-0049) works.
- A script inside the page could still use the key while the tab is open. That is what the CSP is for: `default-src 'none'`, own files only, no inline script, connections only to the API, the storage and the media server.

**What the page asks of the browser.** Supported are current Chrome, Edge and Firefox and Safari 17 or later, found by what they can do and not by their name; anything else, and every phone or tablet, gets a clear page before any sign-in. The whole screen has to be shared (`displaySurface`); a window or a tab is refused where the browser tells. Firefox doesn't tell: it is let through and kept as not checked. A second screen fails the check where the browser says there is one (Chrome and Edge). Leaving the page or full screen is an ordinary focus event, marked as seen by a browser.

**The recording survives.** The camera, the microphone and the screen are each recorded by a `MediaRecorder`, in every browser. The app encodes frame by frame on the page's own thread, which a WebView of its own can afford; in a browser on a busy PC the thread stood still for a second at a time in our tests, and the sound of that second was lost. The next recorder starts before the one before it stops, and a file is dated by its first picture, counted back from its end by its length: a browser says that it records only when its encoder has got going, a second and more late. While the microphone is recorded, the page keeps the computer's sound output running without a sound: Firefox takes a recording's time from it, and without one it counted too slowly on a busy computer, so that five seconds held three to three and a half. The ten-second segments, each encrypted with a key that can't be exported, wait in IndexedDB and are deleted only when the server has acknowledged them. They go up oldest first, one at a time, in storage blocks (`Put Block`), so the speed can be held below what the voice needs, as in the app. A lost connection costs nothing; a reload or a crash costs at most the segment being recorded. At the end the page compares what it made with the server's own list and says so; until then it asks not to be closed. What is left goes up at the next visit, for the seven days the server takes it. The pictures are H.264 in MP4, and VP8 in WebM in Firefox, which makes no H.264. Not VP8 everywhere: Chrome's encoder spends on a picture whatever time there is until the next one, on every core, and a still screen has few pictures; on our PC that was a second of full load for each.

**Where it is served.** Static files in the web app's `public/interview`, on the candidates' host only, with a CSP and a Permissions-Policy of their own. Caddy lets through exactly the API routes the page calls; a test compares them with the code.

## Consequences

- An interview in a browser proves less. For a role where that matters, leave the setting off.
- A changed page can send made-up events and pictures, and there is no released file to compare it with. That is what "app integrity: not checked" means.
- The candidate has to choose the screen to share, and once more after a reload: no browser lets a page do it alone.
- The page must stay open after the end until everything is sent. A browser may also clear its storage when the disk is full; the page asks it not to (`storage.persist`), which it may refuse.
- **Tried on Linux** (Debian, Chromium and Firefox, with made-up camera and microphone): the whole interview with a reload and a lost connection, and every piece at the server. A computer without a working sound output can't test its microphone in Firefox; the check says so after four seconds.
- **Safari was not tried.** Playwright's WebKit has no WebRTC, so it needs a real Mac: the microphone's permission, sharing the screen, MediaRecorder's MP4 segments, the sound starting by itself, and an interview with the lid and the power left alone.
- The storage's CORS rule needs `x-ms-blob-content-type` (`hv storage-init`, or `infra/terraform/storage.tf`), and the web app needs `HV_LIVEKIT_PUBLIC_URL`.
- Every new command of the app needs its browser side; the types don't compile without it.
