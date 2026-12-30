# The whole path in one run

`uv run hv whole-path` walks Hirevion once from beginning to end, as people use it ([ADR-0165](../architecture/adr/0165-the-whole-path-in-one-run.md)): an admin adds a recruiter; the recruiter makes a job, ranks resumes, shortlists and offers times; the candidate books, takes the interview aloud, writes code and finishes; a second person scores without seeing the AI's scores; the recruiter decides; the candidate reads their report and has their data deleted; the audit log shows it all.

Run it before a release and at the end-of-build gate. It takes about ten minutes on a PC with four cores, and spends nothing.

## Before the first run

1. Docker Desktop is running, with about 3 GB of memory free on the PC.
2. The packages are installed (`uv sync`, `pnpm install`), and Microsoft Edge is there, as on every Windows PC. `HV_E2E_CHANNEL=chrome` uses Chrome instead.
3. The image that runs a candidate's Python code exists: `uv run hv code-images python`.
4. ffmpeg is on the path, or was fetched by `uv run hv ffmpeg`.
5. The browser that makes a report's PDF is there: `uv run playwright install chromium`.

It reads no `.env`, needs no running stack, and doesn't touch the one you have running: everything is on free ports, in containers named `hv-audit-e2e-*`.

## Running it

```bash
uv run hv whole-path              # builds the web app and the interview page, then walks
uv run hv whole-path --no-build   # walks on the last build
```

Exit code 0 means that every step passed, that no page complained of anything unexpected, and that the API, the interviewer and the code runner logged no error.

Don't change files or run `next build` in the meantime: the web app is served from its last build, and a second build replaces it underneath.

## When it stops

Everything is in `.ci-local/whole-path/`, which git ignores and the next run empties:

| | |
|---|---|
| `pictures/` | One picture for each thing somebody did, numbered in order. `…-when-it-stopped.png` and `.txt` are what each person had in front of them at the failure, with whatever their page complained of. |
| `failed/` | Playwright's own notes on the failure. |
| `programs/` | The logs of the API, the interviewer, the code runner and the stand-ins. |
| `livekit.log` | The media server's log, without tokens. |
| `set/`, `voice/` | The job, the resumes and the spoken answers of this run. |

Look at the pictures first. A step that fails because a button or a sentence changed is corrected in `recruitment-platform/e2e/whole-path/`: `recruiting.ts` (until the invitation), `interview.ts` (the candidate), `deciding.ts` (after the interview).

- **"The … had an error nobody saw":** the walk passed, but the program logged an error. Its log is in `programs/`.
- **"The image that runs a candidate's code is missing":** step 3 above.
- **Everything is slow:** the time limits follow the PC's speed, up to five times. Above that it stops rather than waits. Close what else is running.
- **A killed run left something:** the next run removes it. By hand: `docker rm -f` for the containers named `hv-audit-e2e-*`, and `docker network rm hv-audit-e2e`.

## What it doesn't show

- **The Windows app itself.** The interview is taken in the browser version, which has the same screens and talks to the same services. The recorder, the guard and the installer have their own tests; the [signing runbook](desktop-signing.md) lists the check of an installed app.
- **A real AI and a real voice.** The AI is the mock, and the speech vendors are stand-ins that hear what came through the media server. The [model checks](local-dev.md) and a live interview show the rest.
- **The interviewer's voice in the recording,** which LiveKit's egress makes: the run plays the screen, the camera and the candidate's microphone.
- **A phone as a second camera.** The candidate goes on without one.
