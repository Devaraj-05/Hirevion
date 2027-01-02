# Hirevion — delivery plan

- **Readers:** the product owner (Devaraj-05) and every Claude Code session or subagent that builds a part.
- **Sources of truth:**
  - `MASTER_IMPLEMENTATION_PLAN.md` holds every part's full deliverables (§14) and PRD coverage (Appendix A).
  - This file holds the order, the dependencies, the exit criteria and the rules.
  - `docs/STATUS.md` holds what is merged, what is in progress and what blocks.

## 1. Goal

- **The target.** Every remaining sub-project, SP-07 to SP-22 plus SP-23's automated parts, is:
  - built and tested;
  - merged to `main` with CI green;
  - covered by an automated run of the PRD §107 golden path on the mock AI.
- **No PRD feature is dropped.** If time runs short, finish in this order:

| Priority | What | Checkpoint |
|---|---|---|
| P0 | §104 MVP: interviews, candidate access, desktop, voice interview, recording, core proctoring, evaluation, live monitoring, reports, third-eye | CP2 + CP3 |
| P1 | Coding interview, advanced proctoring, notifications and webhooks | CP4 |
| P2 | SSO/SCIM, ATS and public API, analytics, administration and governance | CP5 |
| P3 | SP-23 automated hardening: load, fuzzing, ZAP, backup drills, dashboards, cost model | CP6 |

- **Outside what the agents can do.** These need you or a third party, after the build:
  - live tuning on OpenRouter (screening), Nemotron (interviews), Deepgram and, for production, OpenAI (ADR-0034; OpenRouter needs credit first);
  - the desktop hardware matrix (webcams, two monitors, headset, Windows 10, N edition, low-spec laptop);
  - real phones for third-eye;
  - a manual NVDA accessibility pass;
  - certification: an Entra test tenant and the ATS vendor sandboxes (contract tests against mocks are in scope);
  - the code-signing certificate;
  - counsel review of `docs/policies/`;
  - the external pentest.

## 2. Where things stand

See [docs/STATUS.md](docs/STATUS.md).

## 3. The team

- **Every lane runs on the local Windows PC.** The main session coordinates; parts run as background subagents in git worktrees. Everything merges into `main`.
- **Pace.** The account's usage limit, which resets about every five hours, sets the pace more than the number of agents.
  - Run about three subagents at a time.
  - Give each a narrow brief.
  - Resume a stopped subagent instead of restarting it, so its context isn't rebuilt.

| Lane | Builds |
|---|---|
| **A** Candidate access and reporting | SP-07a, 07c, 07b, 18, 17, 21 |
| **B** Desktop and native (needs Windows: Tauri, Rust, webcams, Media Foundation) | SP-08a, then 11 + 12 (client) + 15a in parallel, then 08b/08c, then the 16, 13 and 15b desktop parts |
| **C** Interview AI and realtime | SP-09a, 09b, 09c, 10, 14, 16 (server), the vision agent (15a and 15b server) |
| **D** Quality, media services, identity and governance | The H0 catch-up, SP-12 (server), 13, 19, 22, 20, 23 |

- **Models:**
  - Use the strongest model for the security-critical and complex parts: 07c, 09, 12, 13, 14, 16, 19.
  - A faster model is fine for documentation, CI configuration, i18n and simple CRUD pages.
- **The main session integrates.** It merges any green PR a subagent couldn't merge itself (section 5).

## 4. Contracts first

The desktop calls APIs that other lanes build. The five contracts live in `docs/api/contracts/`. The README there holds the shared rules: DPoP-bound tokens, RFC 9457 error codes, server time and idempotent retries.

- **Review.** Each owning lane reviews its contract first, then implements it exactly.
- **Changes.** A change goes in a small PR that edits the contract and adds a line under its "Changes".
- **The desktop** codes against the contracts until the real endpoints merge.

| Contract file | Provider | Covers |
|---|---|---|
| `candidate-auth.md` | A (SP-07c) | Login with §28's six checks, one-time code verify, device-key registration, refresh, logout, interview list; release check and update manifest |
| `interview-session.md` | C (SP-09a) | Start (LiveKit URL and join token), text answer, complete, session state, clock sync, system-check results |
| `proctoring.md` | C (SP-14) | Proctor session, batched signed and sequenced events (§67 schema), heartbeat, acknowledgements |
| `recordings.md` | D (SP-12) | Segment upload URL, hash-verified acknowledgement, recovery listing |
| `third-eye.md` | D (SP-13) | Issue the pairing QR, redeem, revoke, status events |

## 5. Rules for every part

**Definition of done:**

1. **Plan:** a short plan in `docs/superpowers/plans/` (decisions and the task list; no full code).
2. **Tests first:** failing tests first, then code. That covers backend, web components and Rust.
3. **Local checks:**
   - ruff, mypy, Biome, tsc and cargo clippy, for whatever you touched;
   - the tests you touched;
   - one end-to-end test of the part's main path.
4. **Review:** `/code-review` on the diff, with the findings fixed.
5. **Docs:**
   - the ADR, when a real decision was made;
   - the runbook section;
   - the Appendix A rows;
   - a threat-model section in `docs/security/threat-model.md`;
   - your box here, and `docs/STATUS.md`.

**Merge protocol.** You may merge your own green PRs, by fast-forward only, so every commit stays authored and committed by Devaraj-05.

1. Branch `feat/sp-xx-<name>` from `origin/main`.
2. **Before the PR:**
   - `git fetch origin && git rebase origin/main`;
   - Alembic must show one head: renumber your migration after `main`'s head if needed;
   - regenerate `packages/api-client/openapi.json` (`uv run hv openapi`) and `schema.d.ts` (`pnpm --filter @hirevion/api-codegen generate`) if the API changed;
   - re-run the local checks.
3. **Open the PR.** Push the branch and open a PR to `main`. Run one background CI watcher that polls every 60–90 s; never poll by hand.
   - **While GitHub Actions are off**, don't open PRs or trigger Actions. Push the branch, fast-forward `main` (step 4), and record the commit and what was tested in docs/STATUS.md.
   - **Until the build is complete** (product-owner decision, 2026-11-14: the full gate slowed development), each part runs its relevant tests, lint and type checks, its own live or end-to-end checks, `/code-review`, and `bash scripts/ci-local.sh secrets` when keys or configuration change. The full gate, `bash scripts/ci-local.sh --all`, runs once at the end, before the release, and what it finds is fixed then.
4. **Merge when CI (or, while Actions are off, the local CI) is green:**

   ```bash
   git fetch origin
   git checkout -B main origin/main
   git merge --ff-only feat/sp-xx-<name>
   git push origin main
   ```

   If `main` moved in the meantime, rebase, `git push --force-with-lease` your own branch, wait for green, and retry.
5. **If a subagent can't push to `main`:** leave the PR green with the title prefix `[ready]`, and the main session merges it by fast-forward.
6. **Never:**
   - use GitHub's merge button (it makes GitHub the committer);
   - `--no-verify`;
   - force-push `main`;
   - add Co-Authored-By or any Claude attribution.

**Shared files.** Conflicts there are expected; resolve them like this:

- **Message catalogues** (`recruitment-platform/messages/*.json`): add only your own namespaces; on a conflict, keep both.
- **Permissions** (catalogue, the web's `permissions.ts`, labels) and the authorisation matrix's `EXPECTED` table: append your rows; on a conflict, keep both.
- **Router registrations** in `backend/api/src/hirevion_api/app.py`, and the route manifest: append; keep both.
- **Generated files:** never hand-merge them; regenerate after the rebase.
- **This file:** tick only your own part's box.
- **ADR numbers:** each lane uses its own block, so numbers never collide: lane A 0020–0029, lane B 0018–0019 then 0050–0059, lane C 0030–0039, lane D 0040–0049. Add your row to `docs/architecture/adr/README.md` in number order; on a conflict, keep both.

**Saving credits:**

- **Read narrowly:** this file's sections, the part's §14 entry and the files you change. Search with grep instead of reading whole modules.
- **Compact at part boundaries:** run `/compact` after each merge, so the next part doesn't carry the old context.
- **Let CI do the heavy lifting:**
  - CI runs the full matrix, and only the jobs whose paths changed run on a branch.
  - Locally, run only the tests you touched, plus the part's own end-to-end spec.
- **Push sparingly:** when a part is ready, and once mid-part as a backup at most.
- **Don't touch what you didn't change:** no reformatting untouched files, no regenerating unchanged outputs, no rerunning green suites "just to check".
- **Subagents:** one per independent part, about three at a time (section 3).

## 6. The parts

A box is ticked in the PR that merges the part. Deliverables are in MASTER §14; only what §14 doesn't say is written here.

### Lane A — candidate access and reporting

- [x] **A0** Review `docs/api/contracts/candidate-auth.md`. Depends on: nothing.
- [x] **A1 SP-07a Interviews and invitations.** Depends on: SP-02, SP-06. See MASTER §14 SP-07.
  - Exit: the invitation reaches Mailpit with all eight contents; editing the template afterwards leaves the interview on its pinned version; bulk assignment reports what it skipped.
- [x] **A2 SP-07c Desktop candidate auth and releases.** Depends on: A1. See MASTER §14 SP-07.
  - Exit: a replayed proof, a stolen token without the key, and an outdated version are each refused.
- [x] **A3 SP-07b Candidate portal.** Depends on: A1, D1 policy drafts. See MASTER §14 SP-07 (§6.3).
  - Exit (Playwright): invitation email → set password → the interview is listed; a reschedule request reaches the recruiter.
- [-] **A4 SP-18 Notifications and webhooks — skipped by product-owner decision, 2026-10-25, and taken up again on 2026-12-22 as C9-4 (webhooks) and C9-8 (notifications).** Until then not built; A1's emails and scheduler loop stay as they are. See MASTER §6.14.
- [x] **A5 SP-17 Reports, review and Candidate 360.** Depends on: C4, C5, D2. See MASTER §14 SP-17.
  - Exit: the CP3 golden path passes; every report section is populated from a simulator run; views, downloads and score changes are audited.
- [x] **A6 SP-21 Analytics and KPIs.** Depends on: A5. See MASTER §14 SP-21. Done 2026-12-01 (ADR-0055): `/reports/analytics` with PRD §73's twelve analytics, §74's nine-stage funnel and §106's twenty KPIs under the dashboard's filters and scope, adverse impact (four-fifths rule by source and location), daily roll-ups, captioned tables and a CSV export per table (audited); every definition in one catalogue and `docs/analytics/metrics.md`, tested against a hand-worked seed; axe clean on the charts. Open: the baseline minutes as an organisation setting (D5); API availability and crash rate come from SP-23's dashboards and GlitchTip.
  - Exit: every metric is defined and tested against seed data; every chart passes axe.

### Lane B — desktop and native (the local Windows PC)

- [x] **B1 SP-08a Desktop foundation, part 1.** Depends on: `candidate-auth.md`. See MASTER §14 SP-08.
- [x] **B2 SP-11, SP-12 client, SP-15a desktop**, three subagents in parallel. Depends on: B1. See MASTER §14 SP-11, SP-12, SP-15a.
  - Exit SP-11: a capture-excluded window, a blocked or renamed process, and a second monitor each raise their event within 2 s; no keystroke content is logged.
  - Exit SP-12 client: the chaos tests lose no acknowledged segment; drift stays under 100 ms.
  - Exit SP-15a desktop: CPU stays within budget.
- [x] **B3 SP-08b/08c Desktop foundation, part 2.** Depends on: B2, C1. See MASTER §14 SP-08. SP-08c: ADR-0019.
  - SP-08b merged: the interview path and services.
  - SP-08c: NSIS per-user installer (x64 built and tried: 7.9 MiB, installs and uninstalls without admin), development signing, the signed updater with Update now (HTTPS, minisign signature, `requireSignedVersion`, strictly-newer only), GlitchTip behind a scrubber, and the tauri-driver test with its `desktop-e2e` CI job.
  - Exit met: the tauri-driver test (sign-in → checks → consent → ready) passes; installs without admin rights; an update is signature-verified and a downgrade is refused (`cargo test -p hirevion-desktop --test updater`).
  - Open, moved on:
    - the workspace host for code and whiteboard → B4 (with C6);
    - the third-eye status in heartbeats (`not_required` until D3) → B4;
    - answering the server's `snapshot_requests` (SP-14): heartbeat answers carry them and the desktop ignores them today; it needs a screen/camera JPEG and the `request_id` upload → B4;
    - the ARM64 installer: the script and the manual `Desktop installers` workflow build it; it needs the Visual Studio ARM64 build tools and hasn't run on a runner yet → B5;
    - the production Authenticode certificate and updater key (owner), and a11y beyond the SP-08b screens.
- [x] **B4a Desktop coding console (SP-16).** Depends on: B3, C6. Split from B4 by product-owner decision (2026-11-14: B4 starts with the coding console only). Plan: `docs/superpowers/plans/2026-11-14-b4a-coding-console.md`.
  - Coding (product-owner decision, 2026-10-23; ADR-0033): a notepad-style console to `docs/api/contracts/coding.md`: a monospace text box, the language picked from the question's languages as a label, drafts saved with `POST /workspace`, one Submit, and the text box's integrity events (typing started and stopped, paste, copy, cut with lengths only, focus, blur). No Monaco, no Run, no tests; nothing is executed.
  - Exit met: the desktop e2e types code into the console on the stub backend, sees the draft saved, submits once and moves to the next question; the console's logic is unit-tested (drafts, events, starter code, the clock, the size limit).
- [x] **B4b-1a Desktop snapshot answers (SP-14, desktop side).** Depends on: B3, C5. Plan: `docs/superpowers/plans/2026-10-23-b4-desktop-third-eye-and-snapshots.md` (tasks 1–3 and the snapshot half of 4–5).
  - The heartbeat answer's `snapshot_requests` are answered once each within their two minutes: the screen by Windows Graphics Capture and WIC (at most 1280×720 JPEG), the camera by one frame of the interview's own track from the webview (taken only for a request Rust made); `POST /proctoring/evidence-uploads` with `request_id`, retried with growing waits until the request expires, stopped by a final refusal.
  - Exit met: Rust unit tests (the answerer's retries, expiry and refusals; the camera hand-off), the evidence upload against wiremock, the webview handler's tests, and the desktop e2e still green. Not yet tried against a running API raising a CRITICAL event (see STATUS).
- [x] **B4b-1b Desktop third eye: the phone step (SP-13, desktop side).** Depends on: B3, D3. Plan: the same file, tasks 4–6 (the pairing half).
  - After consent, when the briefing's `third_eye` is `optional` or `required`: Rust issues the code (`POST /third-eye/pairings`, session token + DPoP), draws it as a QR code (`qrcodegen`, MIT) with the link to type as a fallback, and remembers the pairing id per interview (`third-eye.json` in app data, ids only) so a restart keeps a phone in place; the step reads the status every 2 s, offers a new code only when the old one expired or was revoked, continues with a connected phone (or without one when optional); a system check that failed only on a required third eye waits for the phone and is sent again once it is connected; Ready's `409 third-eye-required` leads back to the phone step.
  - Exit met: Rust tests (QR, pairing memory, answers, the stub phone), flow and helper tests, and the desktop e2e through consent → phone → connected → ready.
- [x] **B4b-1c Third-eye status during the interview.** Depends on: B4b-1b. Rust notes the briefing's third-eye mode; a watcher that runs with the proctor session reads the pairing every 5 s and keeps the heartbeat's `third_eye` current (`not_required`, `not_paired`, `connecting`, `connected`, `disconnected`; a failed read keeps the last value); the interview screen shows it as a status badge and warns when the phone's camera dropped. Exit met: Rust and webview tests, desktop e2e (the badge shows the stub's connected phone).
- [x] **B4b-2 Design notes pad (SP-16), instead of a whiteboard** (product-owner decision, 2026-11-15; ADR-0041). Depends on: B4a. A `system_design` question opens the `whiteboard` workspace as a plain-text notes pad (saved every 30 s, on blur and when the question closes); the AI mentions it once; the evaluation weighs the latest notes with the answer (`design_notes`, prompt `evaluation-question-v2`, quotes still only from the answer); the timeline lists each save. Exit met: engine, evaluation and timeline tests, the eval gate on v2, Rust stub and webview tests, the desktop e2e through the notes pad to the end of the interview. The pad restores its notes (`GET /interviews/{id}/workspace/{question_id}`, a follow-up from its parent's), unsaved text is saved before the interview ends, and the interview report shows the notes.
- [x] **B4b-3 Desktop advanced vision (SP-15b).** Depends on: B3, C7. Gaze, pose, phone and obstruction detectors on the device. Done 2026-11-26 (ADR-0054): gaze from MediaPipe's face landmarker against the candidate's resting pose (left, right, down; a warning from 10 s), a phone on the main camera from the object detector once a second (held 2 s), both when the policy checks them; obstruction was SP-15a's. Pose and hands run on the third eye's server agent (C7-2), where the hands are in view; the webcam frames the face.
  - Exit for all of B4b: as in the §14 entries of SP-13, SP-15b and SP-16, for the desktop side.
- [x] **B5 Windows golden path and chaos drills.** Depends on: B3, B4a, B4b-1a to B4b-3. See MASTER §16 (chaos drills).
  - Includes, moved from B3: building and checking the ARM64 installer on a runner.
  - Exit: kill the app, drop the network, unplug a device, fail an upload — each ends with complete recordings, the right events and the interview resumed; the installer checks pass (x64 and ARM64).
  - Done 2026-12-22, all six drills passed again on the merged code 2026-12-31 (ADR-0106, results in `docs/drills/2026-12-b5.md`): six drills on the real app and the x64 and ARM64 installer checks pass, and the faults they found are fixed. Left to the owner: a real phone disconnecting, physical unplugging, and the ARM64 app on an ARM64 PC.

### Lane C — interview AI and realtime

- [x] **C0** Review `interview-session.md` and `proctoring.md`. Depends on: nothing.
- [x] **C1–C3 SP-09a–c AI interview engine.** Depends on: SP-01, SP-06, A1. See MASTER §14 SP-09.
  - Exit: every persona finishes a full interview; a killed agent resumes within 10 s; required skills are covered. The voice p95 is measured on this PC with `hv-voice-bench`.
- [x] **C4 SP-10 Evaluation and AI governance.** Depends on: C3. See MASTER §14 SP-10.
  - Exit: every score has verified evidence; re-runs reproduce; a regressed prompt is blocked.
- [x] **C5 SP-14 Proctoring engine and live monitoring.** Depends on: C3, B2, D2. See MASTER §14 SP-14.
  - Also (moved from D2): evidence snapshots, screen and camera at event time, asked for by SP-14's events.
  - Exit: p95 latency to the dashboard is under 1 s; a reconnect gets the missed alerts; dismissed events are audited.
- [x] **C6 SP-16 Coding, server side.** Depends on: C3. See MASTER §14 SP-16. ADR-0033.
  - Re-scoped by product-owner decision, 2026-10-23: coding answers are typed in a text console and reviewed by AI after the interview; no sandbox, no execution, no Run, no test cases.
  - Exit met: a simulated interview submits code that is stored and reviewed with evidence verified against the code; the time limit keeps the last draft; the coding set passes the eval gate and each removed prompt clause fails a coding metric.
- [x] **AI provider routing** (product-owner decision, 2026-11-14). Depends on: SP-01. ADR-0034. Plan: `docs/superpowers/plans/2026-11-14-ai-provider-routing.md`.
  - OpenRouter serves the screening route (job descriptions, resumes, screening, embeddings, page reading); NVIDIA Nemotron serves the interview route (questions, interview turns, evaluation); Deepgram keeps speech.
  - Exit met: the live checks pass on both providers (structured answers on both tiers, embeddings, page reading) and `hv doctor` validates both keys.
  - Follow-up (open, see STATUS): record each stored vector's embedding model, compare only matching vectors, and re-embed when the model changes.
  - Fallback (product-owner decision, 2026-11-14: "if OpenRouter is not working then use Nemotron"): screening answers, vision and page reading go to Nemotron when OpenRouter can't serve (402, 429, 5xx, unreachable); every vector comes from Nemotron's `nemotron-3.5-embed-1b` (1,536-d). Done, with wire and live tests.
- [ ] **C8 Live voice interview run** (product owner, 2026-11-15: the AI interviewer, with real voice and real AI, before anything else). Depends on: C1–C3, the AI routing (Nemotron + Deepgram keys valid since 2026-11-14).
  - [x] 1. `hv-voice-bench --turns 20` against the local stack, the API and the interview agent on `HV_AI_PROFILE=dev`: a synthetic candidate speaks every answer; the agent asks, waits for the end of the answer, and moves on. Measure p95 from the end of an answer to the AI's first audio (target ≤ 2.5 s) and fix what breaks.
    - Done 2026-11-15. Fixed:
      - Nemotron reasoned on every live turn (15–27 s), so live analysis always fell back to the heuristic. The fast tier now turns its reasoning off, and answers in about 1 s.
      - The evaluation's synthesis ran past the 30 s timeout on every retry, so no interview finished evaluating. Strong-tier, image and page calls now take `HV_LLM_TIMEOUT_SECONDS` (180 s, retries included).
      - The acknowledgement was synthesised on each turn. It now plays from audio made at the start of the interview.
      - The bench reported "no reply" after the interview had ended. It now starts another interview.
    - Result: p50 1.5 s (3.0 s before), 18 of 20 turns at 2.2 s or less, p95 5.9 s. The gap: Deepgram's final transcripts arrived 4–8 s late in the first interview (ADR-0005).
  - First try (2026-11-15) stopped at the phone step: the QR code pointed at `eye.hirevion.localhost`, which a phone can't reach. Fixed for local runs with the Cloudflare tunnel (runbook "Testing the third-eye camera from a phone"). The owner also asked for, and got: where to put the phone under the QR code; one Terms and Conditions checkbox instead of a tick per item; a window that opens maximised and fits a 1280×720 screen.
  - [x] 3. Third-eye placement check (owner, 2026-11-15; ADR-0042, plan `docs/superpowers/plans/2026-11-15-c8-third-eye-preview.md`): the desktop shows the phone's picture; on-device detection turns it green only with the candidate and the whole laptop in view; the candidate confirms; strict, no fallback. The phone can switch to its front camera. Open: the owner's real-phone check.
  - [x] 4. The owner's second try (2026-11-16; ADR-0044): the interviewer's voice played (it was never attached); a voice-only interview screen (the interviewer's words while it speaks, at most 250 characters, Exit at the top right, PRD §32's indicators, no buttons or answer box); interviews last their set time (the question count is a floor; the app submits at zero); one page before the interview (camera and microphone, system check, Terms, phone); an Apple-like desktop and phone page; a second laptop or person blocks the green zone; dark mode. Open: hear the voice in the owner's run (2).
  - [ ] 2. A real interview on the desktop app with the product owner's own voice; review the transcript, the questions asked and the evaluation. Watch for an answer split in two when a final transcript is late (STATUS "Found in testing").
    - First run 2026-11-21: the voice played, but it broke up at the start, one bank question was asked ten times, the interviewer said "Right." after correct answers, and the thank-you page waited for 228 recording parts. Fixed in 5; run again after 6, with ChatGPT open to try 6's apps check and process list.
  - [x] 5. The owner's spoken run, fixed (2026-11-21; ADR-0045): no question asked twice (copies dropped by text; the simulator seeds its library once); neutral acknowledgements; a spoken and written warning that the interview is monitored; one interviewer runner ready before the interview (database driver and ORM loaded, 60 s to get ready); a thank-you page that never waits for uploads; a system check showing only the camera, microphone, network and display (others only when they fail); the phone step's long link no longer overflows.
  - [x] 6. Done 2026-11-21 (ADR-0046). Before Start, a "close other apps" check: the running apps the interview's blocked-apps policy forbids (the briefing carries the rules; the desktop matches its process list with the same matcher as the monitor), each to be closed before Start, with "Check again"; other open apps listed as advice. When the interview starts, the full process list (name, path, publisher) is saved once as an INFO event, beside the existing `BLOCKED_PROCESS_DETECTED` events. Exit: tests for the matcher and the API's briefing, and the desktop e2e. The owner's run with ChatGPT open moved to item 2's next run.
  - [x] 7. Done 2026-11-21 (ADR-0047). The candidate's analytics in the recruiter dashboard after an interview (owner, 2026-11-21: "i need to see the complete analytics in the recruitment dashboard for that particular candidates"). The reports exist (interview, proctoring, coding and candidate reports, review page) but as tables and text. Scope: check every one of them with the owner's real interview of 2026-11-21 and fix what is missing or wrong; one visual analytics view on the candidate's interview (score per skill and per question, the difficulty ladder, time per answer, the evaluation's evidence, the proctoring summary and timeline, the process list at the start); PRD §59's speech analytics from the transcript's timing (response latency, speaking time, pace, pauses, filler words; never shown as proof). Exit: Playwright review of the pages with the owner's real interview (done). The owner's own review moves to item 2's next run.
  - [x] 8. Done 2026-11-22 (ADR-0048). The malpractice pictures for the hiring team (owner, 2026-11-22: "for the admin or recruiter can able to see the analytics. screenshots taken during the interview found any malpractice etc. we dont show anything for the candidate"): the Analytics tab's Integrity part shows the screen, webcam and phone-camera pictures of detected events on request, with the event, source and time; staff with `reports.proctoring.view` only, nothing in the candidate portal; the CSP allows the storage origin.
  - The owner's review of 2026-11-22 (plan: `docs/superpowers/plans/2026-11-22-c8-9-single-attempt.md` for item 9; the four parts in order):
    - [x] 9. One attempt per interview (ADR-0049): one reconnect within 2 minutes from the same laptop, the clock running, then completed as left early and evaluated; a taken interview is refused everywhere; no way back in the app; the recruiter sees the rule and why an interview ended. Open: the owner's live crash-and-rejoin check.
    - [x] 10. Prepared, distinct questions from the JD and the resume (no repeats; plan `docs/superpowers/plans/2026-11-22-c8-10-question-plan.md`): a question plan per interview at easy, medium and hard, sized to fill the time (about 18 for 20 minutes), checked for distinctness (concepts and embeddings), topped up instead of repeated; the generic templates never fill time again; recruiters see a read-only list. ADR-0050. Done 2026-11-22; open: the owner's spoken run on a new interview.
    - [x] 11. Coding decided when scheduling: on/off, languages, minutes and level in the assign dialog; the question from the library or written from the JD; asked before the final questions. ADR-0051. Done 2026-11-24; open: the owner's spoken run with coding on.
    - [x] 12. The interview screen redesigned (three columns: coding only when asked, the AI orb with both speakers' live transcript, the main and third-eye cameras with a watermark; top bar with name, countdown and End Interview), with the skills apple-design, ui-ux-pro-max, design-taste-frontend-v1 and impeccable. ADR-0052. Done 2026-11-24; open: the owner's spoken run on the new screen (live transcript timing, the orb on real audio, the phone's picture).
    - [x] 12a. Stability, fit and one theme (2026-11-26, ADR-0052 amendment): no white screen or stuck close/End mid-interview, the screen fits at 125–150% scaling, and every desktop screen shares the interview's look.
    - [x] 13. The recruiter web app's look (owner, 2026-11-26: "very sloppy; professional, Apple-like", skills apple-design, ui-ux-pro-max, ui-styling). Pass 1 done: the shared ground, cards and translucent top bar, the branded sidebar, KPI tiles, a pipeline board whose columns scroll on their own (the dashboard was ~3,000 px tall). Next, one page group per commit with before/after screenshots: the dashboard's filters as a compact toolbar and its figures grouped by stage; jobs; candidates and Candidate 360; interviews and the interview page; question library; reports; review; administration; the candidate portal. Pass 2 done (2026-12-02): the dashboard's filters as one compact toolbar and its figures in four stage cards; tables as floating cards; the job form in two columns; every plain outlined box (27 files) the product's card; tab bars on one line; the administration, platform and reports hubs with an icon and a line per area. Screenshots light and dark against the dev data. The candidate portal and the interview page took the shared card and tab changes without their own screenshot pass (the portal needs a candidate sign-in).
  - The owner's review of 2026-12-02 (a spoken run; design `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md`; the four parts in order):
    - [x] 14. Coding mode and subtitles (ADR-0071, plan `docs/superpowers/plans/2026-12-02-c8-14-coding-mode-and-subtitles.md`): the coding card only while a coding or design question is open; for coding the AI reads the question, stops listening and the console takes its place until Submit or the time limit; subtitles instead of the scrolling transcript; a clarification repeats the question; a reminder for every critical event. Done 2026-12-02; open: the owner's spoken check.
    - [x] 15. Honest checks (ADR-0072, plan `docs/superpowers/plans/2026-12-02-c8-15-honest-checks.md`): the reason of every service problem logged; the face module fails only after 5 failed frames in a row or 15 s without one, restarts alone and clears its warning when back; face tracking its own status item, the main camera only for the camera; the side camera "Not connected" with no phone paired. Dropping uploads answered 404 was not done: the same answer comes for another candidate's interview on a shared computer. Done 2026-12-02; open: the owner's spoken check.
    - [x] 16. Eye check and look-away warning (ADR-0073, plan `docs/superpowers/plans/2026-12-02-c8-16-eye-check.md`): five points before Start (top-left, top-right, bottom-right, bottom-left, centre), a click counted only with a clear face reading, the centre judged once (no retries) and a failure flagged for the recruiter; numbers only, as `GAZE_CALIBRATED` / `GAZE_CALIBRATION_FAILED`; gaze judged against the check; "Please keep your eyes on the interview screen" after 3 s away. Done 2026-12-02; open: the owner's spoken check.
    - [x] 17. Background apps (ADR-0074, plan `docs/superpowers/plans/2026-12-02-c8-17-background-apps.md`): no list shown, one warning; Start refused while any app the look finds runs (blocked, background or open), in the native start command too and on rejoin; a failed look tried twice, then the start goes on; a debug-build-only switch (`HV_DESKTOP_ALLOW_OPEN_APPS=1`). Done 2026-12-03; open: the owner's live test at the end of the build, without the switch.
  - The owner's request of 2026-12-04 (design `docs/superpowers/specs/2026-12-04-c8-18-evidence-and-reports-design.md`):
    - [x] 18. A picture for every proctoring event (ADR-0075, plan `docs/superpowers/plans/2026-12-04-c8-18-a-picture-for-every-event.md`): every event at WARNING or above asks for one picture, the webcam for the candidate, the screen for the computer; one per event name every 30 s, 120 an interview. Done 2026-12-04; open: the owner's spoken check.
    - [x] 19. Clear interview reports (ADR-0076, plan `docs/superpowers/plans/2026-12-04-c8-19-clear-interview-reports.md`): a summary header (the AI's score and band, the integrity level, the length) and five tabs (Overview, Questions & answers, Integrity with filterable, enlargeable pictures, Transcript, Details) on the interview page; the AI's scores shown at once; the report page opens with the same summary. Done 2026-12-04; open: the owner's review of the pages.
    - [x] 20. Three pictures for a look-away (ADR-0077, design `docs/superpowers/specs/2026-12-04-c8-20-look-away-pictures-and-review-design.md`): the screen, the webcam and the phone (vision agent) at the same moment, one row per event; looking up counts. Done 2026-12-05; open: the owner's spoken check with the phone paired.
    - [x] 21. The review workspace redesigned (wireframe 1, ADR-0078): header with the summary, a large player with a switch between the recordings, the transcript following it, tabs (Evaluation, Integrity, Code, Candidate release) and a sticky decision panel; events grouped by kind. Done 2026-12-05; open: the owner's look at it on a real interview with assembled recordings (ffmpeg isn't installed on this PC).
  - The owner's request of 2026-12-05 (the recruiter and admin web app redesigned, "professional ui/ux and apple design"; only what was asked, the rest removed; design `docs/superpowers/specs/2026-12-05-c8-22-web-redesign-design.md`; the seven parts in order, no code review (owner, 2026-12-02)):
    - [x] 22. The new look, the shell and removing the old pages (ADR-0079, plan `docs/superpowers/plans/2026-12-05-c8-22-new-look.md`): grey ground, grouped cards, one blue (`#0066cc` for AA), the system font, a Mac-style sidebar with the account menu at its foot; signing in lands on Jobs; the dashboard, Candidates, Candidate 360, data requests, questions, reports, notifications, the command menu and every admin page but Users deleted from the web app (their server APIs stay). Done 2026-12-05.
    - [x] 23. Server (security-critical): recruiters see only their own jobs (`'own'` access scope and migration; every scoped caller covered), `POST /jobs/import` (a draft job from a file, filled in by the parse), DOC/RTF/ODT/HTML/Markdown readers for jobs and resumes (`olefile` the only new dependency), `ScreenRequest.count` (rank the oldest N unranked), screening and question plans from the application's own resume, and the job list's counts.
    - [x] 24. The Jobs page (Upload job, any format; the list with its counts; the admin's Recruiter column) and the job's Job Description and Resumes tabs; `/jobs/new`, the Details form, Candidates, History and Screening settings tabs deleted. (ADR-0081, plan `docs/superpowers/plans/2026-12-05-c8-24-jobs-page.md`: the pipeline strip on each row and on the job; an Upload job sheet, one job per file, followed until it's read; the admin's recruiter filter, with the recruiter after the reference rather than its own column; tabs kept in the URL; Edit details as a sheet; `GET /jobs/{id}/resumes/summary`; the job's counts gain completed, selected and the description's status.)
    - [x] 25. The Ranking tab ("Rank N of {unranked}", progress, pages of 25/50/100 with previous/next, the unranked count, checkboxes and Schedule interviews) and the Schedule dialog (window, length, coding, send now); `AssignBody.duration_minutes` and the organisation's standard template; the templates pages deleted. (ADR-0082, plan `docs/superpowers/plans/2026-12-05-c8-25-ranking-and-scheduling.md`: the standard template is made once from the interview defaults, with no skills and `use_jd` on, stored as `organization_settings.standard_template_id` (migration 0034) and made again if archived; the screening summary gains `unranked` and each ranked row its latest interview status; the end of a run is said in the rank control rather than a toast; the tab's stage actions, assignment and exports removed, their APIs kept.)
    - [x] 26. The job's Interviews tab and the Interviews page (stat tiles, a job picker, the candidates' table with status and a Result dropdown, reasons for select/reject); `InterviewSummary` gains the hiring status, score and recommendation; the old list and interview page deleted. (ADR-0083, plan `docs/superpowers/plans/2026-12-06-c8-26-interviews.md`: `InterviewSummary` gains `candidate_email`, `hiring_status`, `result_choices` and `overall_score` (latest ready evaluation), each behind its permission; no `recommendation`, since the evaluation has none, so the score's band is shown in words; no result is offered while an interview is still to come, since the API refuses one then (cancel first); the dashboard gains `selected` and `rejected`; an interviewer gets every interview they review, with no picker; the reschedule and cancel dialogs moved to `interview-dialogs.tsx`, `analytics-panel.tsx` kept for C8-27.)
    - [x] 27. The Evaluation page and the job's Evaluation tab (job and candidate pickers; Summary, Conversation, Proctoring with background apps and the three-picture rows, Code when asked); `GET /interviews/{id}/proctoring/applications`; the review route deleted. (ADR-0084, plan `docs/superpowers/plans/2026-12-06-c8-27-evaluation.md`: owner chose "Add it to the desktop", so the desktop sends `APPLICATION_OPENED`/`APPLICATION_CLOSED` for each app with a window (no titles, no path) and the server keeps them as records, out of every count; the route is `GET /proctoring/{id}/applications`, one row per app run across its processes, blocked with its category's name; the list gains `status_group=finished` and `InterviewSummary` gains `started_at`/`ended_at`; Footage has a row for every look-away, pictures or not, and folds one app's repeated alerts into one row; times run from the interview's `started_at`; the job picker is shared with the Interviews page; the review route, hiring and screening panels, report card and analytics panel deleted. The apps list needs a new desktop build for the owner's run.)
    - [x] 28. The admin's Recruiters page and one recruiter's page (`GET /admin/recruiters`, invite, deactivate, reactivate); `admin/users` deleted; then `DESIGN.md` from the finished app. (ADR-0085, plan `docs/superpowers/plans/2026-12-06-c8-28-recruiters.md`: the routes are `GET /api/v1/recruiters` and `/recruiters/{user_id}` beside `/users`, with no `/admin` prefix; each recruiter's figures (jobs, open, resumes, ranked, interviews, held, selected, rejected) come from four grouped queries over the jobs they own, last active from their sessions, and every page carries totals over all recruiters; invite (the Recruiter role, the admin's language, so the `own` scope), deactivate (asked first), reactivate and resend use the `/users` routes with step-up; one recruiter's page has the pipeline strip over their jobs and the Jobs table fixed to them; `/admin/users`, `src/admin/users/*`, `admin/fields`, `admin/role-name` and the unused admin calls deleted, so other roles are managed through the API only; `recruitment-platform/DESIGN.md` written from the finished app. Done 2026-12-06.)
    - [x] 29. Owner, 2026-12-07: "for testing give me another option when i deploy it on server we can strictly test the background apps, but you need to record every background apps that are running during the interview" (answers: Build it now, Server decides). (ADR-0088, plan `docs/superpowers/plans/2026-12-07-c8-29-background-apps-server-policy.md`: the briefing gains `open_apps` from `HV_INTERVIEW_OPEN_APPS` (unset: development and test allow, anything else closes; production always closes); with `allow` the desktop offers "Continue anyway (test server)", its Start command doesn't refuse and rejoining isn't held back; the debug-only `HV_DESKTOP_ALLOW_OPEN_APPS` switch removed. The desktop records every background app (no window, a path outside the Windows directory, not the interview's own; one per name): `APPLICATION_OPENED` with `background: true` once one started during the interview has run 5 s, `APPLICATION_CLOSED` a minute after its last process exits (a returning process cancels it; sent at once when the interview ends), at most 300; the inventory marks `interview_app`. The server folds them from the inventory and those events into rows with `background: true`, leaving out names already in the main list; Evaluation → Proctoring shows "Apps with a window" and "Background apps". Done 2026-12-07.)
    - [x] 30. Owner, 2026-12-08: "when i click on upload a job it is opening another side panel view it is not opening the file manager" and "why im unable to schedule the interview for the candidates. the schedule should be sent real interview email to the candidate ... first we can send through the smtp. no paid services." (ADR-0089: Upload job opens the file manager at once and the sheet follows the files chosen; the Schedule dialog opens a draft job (resumes a paused one) before scheduling, shows a refusal such as `job-incomplete` and schedules nothing then, and can't schedule for a closed job or a reader without `jobs.create`; real email through any free SMTP account (`HV_SMTP_USERNAME`/`PASSWORD`/`STARTTLS` in `.env.example`, Gmail with an app password), checked with `uv run hv mail-test <address>`. Done 2026-12-08.)
    - [x] 31. Owner, 2026-12-08: "we should have to options like either we can upload or we can paste it" (the job description). (ADR-0090: `POST /jobs/import` takes `text` as well as `file`, titled from the first line and filled in once read; the Jobs page gains Paste description beside Upload job, and the New jobs sheet offers Upload files / Paste text. Done 2026-12-08.)
    - [x] 32. Owner, 2026-12-10: "the interview scheduling pop up window is not responsive it is overflowing", and a duplicate-key error in a candidate's ranking explanation. (ADR-0092: dialogs fit the window and scroll; each evidence line shown once. Done 2026-12-10.)
    - [x] 33. Owner, 2026-12-10: "dont rank resumes automatically after uploading only rank when resumes selected and click on rank resumes". (ADR-0092: the Ranking tab lists the unranked resumes to choose, and Rank sends only those; `applications?stage=` filter. Done 2026-12-10.)
    - [x] 34. Owner, 2026-12-10: "after download candidate need to login with the username and password mentioned in the mail ... each candidates should have different password. and username should be there mail id." (ADR-0091: the invitation carries the email address and a password made for the candidate, sealed under `HV_MAIL_KEY` until sent; a password the candidate chose is kept. Done 2026-12-10.)
    - [x] 35. Screening redesign 1/7 (owner, 2026-12-10: enterprise-grade, evidence-based screening and shortlisting): the job criteria profile. (ADR-0093, plan `docs/superpowers/plans/2026-12-10-c8-35-job-criteria-profile.md`: JD extraction v2 with gates only by explicit wording; skills with kind, weight, gate, minimum evidence and alternatives; typed requirements with on_fail and if_absent; versioned; `GET/PUT /jobs/{id}/criteria`. Done 2026-12-10.)
    - [x] 36. Screening redesign 2/7: resume intelligence. Resume parse v2 in one richer call (positions with duties, technologies, employment type; projects with context; field statuses found / not_found / ambiguous); deterministic dates, a months-based experience engine (overlaps merged, internships and projects apart, uncertainty kept) and a skill evidence index (professional / internship / project / mentioned, with quotes); taxonomy relations (related / implies / broader) and grow the curated list; `hv taxonomy import-esco` for the ESCO CSV package (owner decision), with licence check and attribution. (ADR-0094, plan `docs/superpowers/plans/2026-12-17-c8-36-resume-intelligence.md`: 696 curated skills with implies / related / broader relations and ambiguity rules; migration 0038 (sources, ESCO URI, positions, `skill_relations`); `hv taxonomy import-esco` with the ESCO notice in `hv licenses` and `docs/legal/data-sources.md`; `resume-parse-v2`; `candidates/intelligence.py` kept per resume; the evaluation scores job dates, types, technologies and months. Done 2026-12-17.)
    - [x] 37. Screening redesign 3/7: the eligibility engine. PASS / FAIL / NEEDS_REVIEW / UNKNOWN per requirement and gate skill, with reason and source; a failed parse is never FAIL; overall FAIL only for a gate with on_fail=not_eligible (the Not eligible list, recruiter confirms); recruiter verification of a requirement, audited, recomputed without AI. (ADR-0095, plan `docs/superpowers/plans/2026-12-17-c8-37-eligibility-engine.md`: `screening/eligibility.py` with no AI; migration 0039 (`screening_results.eligibility`, `requirement_verifications`); knock-outs are the failed gates; `POST`/`DELETE /applications/{id}/screening/requirements/{key}`. Done 2026-12-17.)
    - [x] 38. Screening redesign 4/7: the hybrid matching engine. Exact and equivalent matches on the evidence index (no keyword repetition), taxonomy relations kept separate, section passages in pgvector (`document_passages`) for semantic retrieval, a constrained LLM evidence evaluation (`screening-evidence-v1`: quotes inside cited passages, an unverified MATCH becomes UNKNOWN), and experience relevance in months. (ADR-0096, plan `docs/superpowers/plans/2026-12-17-c8-38-hybrid-matching.md`: `screening/passages.py`, `screening/matching.py`, `screening/evidence.py`; migration 0040 `document_passages`; resume passages embedded after the parse; `match_application` ready for C8-39 to store and score. Done 2026-12-17.)
    - [x] 39. Screening redesign 5/7: scoring, ranking and shortlist. Deterministic credits by evidence level, categories (must-have 35, experience 25, responsibilities 15, projects 10, education 10, preferred 5) with stored contributions, preferred capped by must-have coverage, configurable match categories, buckets (eligible / review / not eligible), sorting, a suggested shortlist; ScreeningConfig scheme 2; result versions recorded; v1 results kept. (ADR-0097, plan `docs/superpowers/plans/2026-12-17-c8-39-scoring-ranking-shortlist.md`: `screening/scoring.py`; scheme 2; v1 assessment removed; buckets, filters, sorts and the suggested shortlist; migration 0041. Done 2026-12-17.)
    - [x] 40. Screening redesign 6/7: the recruiter screening UI. Ranking tab figures, bucket tabs, rows with experience, category, eligibility, top skills and gaps; the evaluation sheet A–G with shortlist, review, reject with reason, verify a requirement, notes; the matching-criteria editor and scoring settings on the job. (ADR-0098, plan `docs/superpowers/plans/2026-12-17-c8-40-recruiter-screening-ui.md`: the Ranking tab in buckets with filters and sorts in the URL, the evaluation sheet A-G, the criteria and scoring panels with their edit sheets. Done 2026-12-17.)
    - [x] 41. Screening redesign 7/7: evaluation and calibration. Labelled scenario resumes and JDs (dev and test splits); per-criterion precision and recall, eligibility accuracy, NDCG@10, P@K, R@K, evidence coverage, ranking stability; operational tests; thresholds and credits set from the dev split. (ADR-0099, plan `docs/superpowers/plans/2026-12-17-c8-41-evaluation-calibration.md`, report `docs/evals/2026-12-screening-v2.md`: scenarios with truth per criterion, `hv eval-screening` v2, thresholds 90/70/35 from dev, operational tests. Live AI runs wait for budget. Done 2026-12-17.)
    - [x] 42. The desktop blockers (owner, 2026-12-18, from that day's UI/UX review; ADR-0103, plan `docs/superpowers/plans/2026-12-18-c8-42-desktop-blockers.md`): the apps check names every app that holds Start, looks again by itself and gives the company's support address (blocking unchanged); the eye check always ends (two misses move on, Skip, Esc; none for an approved gaze or assistive-technology need); the interview screen leads with the current question in full, with captions, a small orb, one place for notices in every layout and a slim interviewer bar while coding; problems and check results in words; solid buttons, one red; the code box and notes fill their card. Done 2026-12-22. Its Rust stub change and the desktop e2e wait for the C++ build tools (B5).
    - [x] 43. Words and trust, desktop part 2 of the review: the Terms before the system check, with what is recorded listed on the page and neutral rules instead of the red shield; no "CONFIDENTIAL" mark on the candidate's own picture; the look-away nudge at the server's 10 seconds, not 3; "Need an adjustment?" on the interview's card; help, "Forgot password?" and what to expect; a last screen that names the company and what happens next. With it (owner, 2026-12-22: "voice only", "enterprise-grade", "brutality"): typed answers removed from the product (the code area is the only typing; what is said while coding reaches the review), and every desktop screen redesigned from a written review. (ADR-0104, migration 0045, review `docs/reviews/2026-12-22-desktop-brutal-review.md`. Done 2026-12-22. Its Rust stub changes and the desktop e2e wait for the C++ build tools (B5).)
    - [x] 44. The recruiter web app's findings from the same review, in this order: every form sends `method="post"` (a submit before the page's scripts load puts the password in the address, history and logs); an "Awaiting decision" home for interviews; closing a job asks first; a resume can be opened; ranking and scheduling for hundreds of resumes (rank the next N, search, a sticky selection bar, names in the schedule dialog); the 14 px root that shrinks all its text by an eighth. (ADR-0105. Done 2026-12-22. Still open from the review: W7 the Proctoring tab's order, W8 keyboard shortcuts and kept list positions, W9 the pipeline strip's meaning, W10 the admin's view of who needs attention.)
  - Exit: the benchmark completes on real AI with p95 ≤ 2.5 s (or the gap is recorded with its cause), and one real spoken interview is completed and evaluated.
- [ ] **C7 Vision agent (SP-15a and SP-15b server).** Depends on: C5, D3. See MASTER §14 SP-15a, SP-15b.
  - [x] C7-1 (owner, 2026-11-16; ADR-0043, plan `docs/superpowers/plans/2026-11-16-c7-third-eye-vision-agent.md`): a server vision agent watches the third eye for a second person (held 3 s) and any phone (2 s); each is a CRITICAL third-eye event with a snapshot, a nudge and the AI's reminder. Checked live with a scripted phone; the owner's spoken check is next.
  - [x] C7-2 (owner, 2026-11-26: "improve proctoring"; ADR-0054): the third eye's secondary screen, the candidate out of view, hands out of view (MediaPipe Pose), unusual movement and a moved phone; both cameras correlated (`both-cameras`); a second voice from Deepgram's diarisation; repeated phrases in the analytics. Precision and recall per signal and false positives per 45 minutes on a seeded labelled set with modelled detector error, all ≥ 0.99 and within budget (`python -m hirevion_vision_agent.evaluation`).
  - [ ] C7-3: the exit on real data: the detectors scored on the owner's labelled recordings of real rooms and phones (the C7-2 numbers measure the rules on modelled detector error, not the detectors); then prosody (§59), typing posture (§58) and the server re-checking the device's critical events (`CLIENT_INTEGRITY_WARNING`). Needs the owner's recordings.
  - Exit: each detector's precision and recall is reported on the labelled set; no signal is shown as proof.
- [ ] **C9 The product audit's open items (owner, 2026-12-22: "complete all the 68 partially implemented and then fully implement the remaining 23").** The list with each item's "done" sentence is `docs/reviews/2026-12-22-audit-checklist.md`; an item is ticked there only when it is proven. It takes back three earlier decisions: code is run (C6, 2026-10-23), notifications and webhooks are built (A4, 2026-10-25), and the invitation has no password in it (2026-12-10).
  - [x] C9-1 Fair interviews and scores: Q1, 3–5, 8, 9, 11, 12, 16, 24, 46–48, 50, 52–54, 57, 60, 62, 64, 66, 68, 70, 73, 75–77, 83 (ADR-0107 to 0109).
  - [x] C9-2 The voice, the network and live help: Q17–23, 69, 160 (ADR-0110, 0113, 0114, 0116, 0166).
  - [x] C9-3 The desktop app's checks and its release: Q117, 121–123, 127, 129, 131, 135, 136 (ADR-0111, 0112, 0115, 0163).
  - [x] C9-4 Recruiters, admins and candidates: Q36, 39, 40, 42, 44, 103, 109, 111, 112, 140, 149, 164, 165 (ADR-0121 to 0129, 0135).
  - [x] C9-5 Screening: Q30 to 32, Q99 (a thousand resumes at once, 14 of 14 checks on 2026-12-31), Q100, Q105 (ADR-0131 to 0134, 0136).
  - [x] C9-6 Coding answers run in a sandbox, accepted approaches, a verdict: Q13, 14, 79 (ADR-0141, 0142).
  - [x] C9-7 Comparing candidates, fairness, past candidates: Q84, 95, 102 (ADR-0143, 0144).
  - [x] C9-8 Notifications, calendar, text messages, the sending domain: Q108, 113–115 (ADR-0152 to 0154).
  - [ ] C9-9 New ways in: careers pages Q104, Hindi Q59, the photo check Q124, interviews in a browser Q132 (waits for a real Mac) (ADR-0151, 0161, 0162, 0164).
  - [x] C9-10 Operations: backups Q156 and alerts Q158 done; costs Q159 and Q161, load Q153 and Q154, the internal security test Q151, the EU AI Act file Q150, the cloud as code Q157 (ADR-0137 to 0139, 0145, 0171).
  - [x] C9-11 Accessibility on every page Q163; the whole path in one automated run Q45 (ADR-0165).
  - [x] C9-12 The recruiter app's four fixes from the UI/UX review (W7 to W10): proctoring with the events first, shortcuts and lists that keep their page, the pipeline strip's next step, recruiters by decisions waiting and their jobs handed over (ADR-0172). Not from the audit.
  - Exit: every item is ticked, or waits only for something the owner alone can give (a certificate, a live key, real people); the full local gate passes. The gate passed on 2026-12-31 (what it found: ADR-0173 and `docs/STATUS.md`); Q132's Mac is left.

### Lane D — quality, media services, identity and governance

- [x] **D0** Review `recordings.md` and `third-eye.md`. Depends on: nothing.
- [x] **D1 Catch-up H0** (what SP-04a to SP-06 skipped). Depends on: nothing. Plan: `docs/superpowers/plans/2026-10-09-h0-catch-up.md`.
  - [x] Policy drafts in `docs/policies/`.
  - [x] CI gates: `pytest-cov` failing below 85% on `hirevion_core` domain modules, plus Vitest coverage; Semgrep and Bandit; osv-scanner over all the lockfiles; `pip-licenses` and `license-checker`; Trivy and a Syft SBOM for the API image.
  - [x] Traceability: `hv trace --check`, run in CI.
  - [x] Threat models for SP-01 to SP-06.
  - [x] Code review: `/code-review` over the SP-04a to SP-06 code, with the findings fixed.
  - [x] Dashboard: KPIs from real data (PRD §10) for jobs and candidates.
- [x] **D2 SP-12 Server side.** Depends on: SP-01, `recordings.md`. See MASTER §14 SP-12. Plan: `docs/superpowers/plans/2026-10-10-sp-12-server-recording.md`.
  - Exit: as in MASTER §14 SP-12 (with B2's client). Egress moved to D3, evidence snapshots to C5.
- [x] **D3 SP-13 Third-eye.** Depends on: C3, D2. See MASTER §14 SP-13. Plan: `docs/superpowers/plans/2026-10-12-sp-13-third-eye.md`.
  - Also (moved from D2): LiveKit Egress of the conversation audio and the third-eye video.
  - Exit: a reused token is refused; revoking kicks the old device; a locked phone is flagged within 10 s.
- [x] **D4 SP-19 Enterprise identity** (includes TOTP MFA, moved from SP-02). Done 2026-12-18 (D4-1 to D4-5, ADR-0086, ADR-0087, ADR-0100 to ADR-0102); the live Entra ID, Okta or ADFS runs are the owner's. Depends on: SP-02. See MASTER §14 SP-19. Split into five parts (2026-12-06), each security-critical:
  - [x] D4-1 (ADR-0086): TOTP two-step sign-in. RFC 6238 codes, each step used once; secrets sealed with AES-256-GCM under `HV_MFA_KEY`; ten single-use recovery codes; no session until the second step, wrong codes counting towards the lockout; set-up at sign-in when required, or in Account (step-up, session rotated); required for Platform users always and for organisation admins by default (`GET/PUT /organization/security`, API only); seeded admins enrolled from the seed password, `hv totp`. Plan: `docs/superpowers/plans/2026-12-06-d4-1-totp-mfa.md`. Done 2026-12-07.
  - [x] D4-2 (ADR-0087): OIDC single sign-on. One connection per organisation (Entra ID pinned to its tenant, or any OIDC provider; `GET /organization/sso`, `PUT/DELETE /organization/sso/connection`, API only, step-up); our own PKCE client with strict ID-token checks and SSRF-safe fetches; client secrets sealed under `HV_SSO_KEY`; domains verified by DNS TXT (`dnspython`); home-realm discovery from the sign-in page; browser-bound single-use flow state; linking by subject, else by email in a verified domain; just-in-time provisioning with the role mapping; no Hirevion TOTP for SSO sign-ins; step-up through the provider; a local Keycloak (`hv up --sso`, `hv sso-dev`) and its e2e spec. Plan: `docs/superpowers/plans/2026-12-07-d4-2-oidc-sso.md`. Done 2026-12-07. Owner hands-on: a live Entra ID test with a real tenant and app registration.
  - [x] D4-3 (ADR-0100): SAML 2.0 single sign-on, with signature-wrapping attacks refused. A second protocol on the one connection (migration 0042: sign-in URL, one to three signing certificates, email attribute; set up from metadata XML or fields, API only, step-up). One service provider per deployment (`HV_SAML_SP_ENTITY_ID`, public metadata). Started by us only (unsigned HTTP-Redirect AuthnRequest, `ForceAuthn` for step-up). The cross-site ACS POST only parks the response; the same-site finish checks the browser-bound cookie. Hardened parsing (no DTD, entities or network; comments removed). signxml against the configured certificates only, one reference to the signature's own parent, only signed data read: XSW1–XSW8 refused. Strict response and assertion checks and replay refusal. The claims go into OIDC's linking, provisioning and step-up. A Keycloak SAML client, `hv sso-dev --saml` and a gated e2e spec. Plan: `docs/superpowers/plans/2026-12-17-d4-3-saml-sso.md`. Done 2026-12-17. Owner hands-on: live Entra ID, Okta or ADFS checks.
  - [x] D4-4 (ADR-0101): SCIM 2.0 provisioning, passing the compliance tests. `/api/v1/scim/v2` with discovery, Users and Groups (list, `.search`, create, get, PUT, PATCH, DELETE) and SCIM errors; one token per organisation (an API key with the internal `scim` scope), issued by an organisation admin with a step-up and revocable; existing accounts matched by `userName`; what the provider sent kept as sent (migration 0043); emails unique and never in another organisation's verified domain; `active: false` disables and ends sessions, DELETE deprovisions and a later POST revives; groups stored, roles from mapped groups through the SSO role mapping (re-synced on mapping changes), the last-admin rule kept; the full filter grammar as allowlisted SQL; RFC PATCH with Entra ID's habits; scim2-tester's whole contract passes in-process (107 checks, 4 optional skipped); `hv scim-dev`. Plan: `docs/superpowers/plans/2026-12-17-d4-4-scim.md`. Done 2026-12-17. Owner hands-on: Microsoft's SCIM Validator or a live Entra ID or Okta app through a tunnel.
  - [x] D4-5 (ADR-0102): passkeys (WebAuthn) and the SSO-only mode. Passkeys verified by py_webauthn (the one new dependency; the relying party is the web origin's host): discoverable, user-verified passkeys registered on Account (step-up, at most 10, `none` attestation, migration 0044); single-use ceremonies in Valkey bound to their session; sign-in without a username (`auth_passkey_lookup`; no TOTP; a counter going back refused) and passkey step-up; rename and remove. The SSO-only mode (`PUT /organization/security` `sso_only`, needs an enabled SSO connection) refuses members' passwords, passkeys, step-ups, set-ups and resets (403 `sso-required`) while organisation admins keep theirs (break-glass). Web: "Sign in with a passkey", the Passkeys card, "Confirm with a passkey", both locales; the e2e spec with Chromium's virtual authenticator passes. Plan: `docs/superpowers/plans/2026-12-18-d4-5-passkeys-sso-only.md`. Done 2026-12-18. Owner hands-on: real authenticators (a phone, Windows Hello, a security key, a password manager).
  - Exit: Keycloak logins work; SCIM compliance passes; SAML signature wrapping is refused.
- [x] **D5 SP-22 Administration and governance.** Done 2026-12-01 (D5-1 to D5-4d, ADR-0056 to ADR-0062). Depends on: A5, C5. See MASTER §14 SP-22.
  - [x] D5-1 (owner, 2026-11-26; ADR-0056): retention per PRD §84 class (organisation-set, audited; audit logs kept at least a year and never pruned), the sweep every 6 hours (holds respected, each deletion audited), legal holds on a candidate or an interview, a data-subject export walked from the schema (secrets left out, files listed), and erasure under a step-up (refused under a hold); Administration → Retention and the request actions. Done 2026-12-01.
  - [x] D5-2 (ADR-0057): the proctoring policy editor (presets shown, each event's weight over the defaults, escalation/gaze/nudges through the API, the accommodations candidates may ask for) and the app rules an organisation adds on top of the platform's, never by name alone; the platform's app category catalogue and inherited rules, written only in the platform tenant (row-level security). Done 2026-12-01.
  - [x] D5-3 (ADR-0058): AI configuration (profile and models per route by name, prompt versions used per purpose, the budget warning share, audited; screening thresholds already the organisation's own), usage against quotas, and quotas the platform sets per organisation (both audit chains); the platform's AI view. Quota enforcement in the AI router left for later. Done 2026-12-01.
  - [x] D5-4a (ADR-0059): the audit-log viewer for the organisation and the platform (filters, chain check, audited CSV export; opening or exporting another organisation's log recorded). Done 2026-12-01.
  - [x] D5-4b-1 (ADR-0060): branding settings (name, accent at 4.5:1, logo from its bytes), the public logo by hash, emails and the recruiter shell. Done 2026-12-01.
  - [x] D5-4b-2 (ADR-0060): branding on the candidate portal, the desktop interview app (logo fetched natively, shown as a `data:` image) and the third-eye page. Done 2026-12-01.
  - [x] D5-4c (ADR-0061): platform health (counts only) and the deployment's security settings (read-only, like Platform → AI). Done 2026-12-01.
  - [x] D5-4d (ADR-0062): localisation packs (UI strings in every app, email templates, interview instructions and the notice, policy text per language; a completeness test). Done 2026-12-01.
  - Exit: retention respects holds; the DSR bundle is complete; every change is audited.
- [x] **D6 SP-20 ATS integrations and public API.** Done 2026-12-01 (D6-1 to D6-3c, ADR-0063 to ADR-0065; live vendor certification needs sandbox credentials). Depends on: A5 (the outbound webhook adapter was skipped with A4). See MASTER §14 SP-20.
  - Exit: as in MASTER §14 SP-20.
  - [x] D6-1 (ADR-0063): the public API (read-only jobs, applications, interviews, results) with scoped, hashed organisation keys, rate limits and published docs; Administration → API keys. Done 2026-12-01.
  - [x] D6-2 (ADR-0064): the provider-neutral ATS adapter interface, the idempotent sync with external-id mapping, the custom REST adapter (field mapping, SSRF-safe), the boundary lint rule, Administration → Integrations. Done 2026-12-01.
  - [x] D6-3a (ADR-0065): the Greenhouse (Harvest v1) and Lever (Data API v1) adapters with contract tests on mocks of their documented APIs. Done 2026-12-01.
  - [x] D6-3b (ADR-0065): the SAP SuccessFactors (OData v2) and Oracle Recruiting (Fusion HCM REST) adapters with contract tests on mocks of their documented APIs. Done 2026-12-01.
  - [x] D6-3c (ADR-0065): the Workday (REST, OAuth refresh token) and iCIMS (Search and Workflows APIs) adapters with contract tests on mocks of their documented APIs. Done 2026-12-01.
- [x] **D7 SP-23 Automated hardening.** Depends on: everything above. See MASTER §14 SP-23. All six parts done 2027-01-02.
  - Exit: the §107 golden-path test passes on the mock (with C's simulator); every CI gate is green; the §105 checklist status is recorded.
  - [x] **D7-1 Security verification:** the PRD §97 audit-coverage test and seeded parser fuzzing; the bugs it found fixed (ADR-0066).
  - [x] **D7-2 Capacity:** a load test on the `mock` profile, with performance budgets (ADR-0067, `docs/runbooks/load-testing.md`).
  - [x] **D7-3 Recovery:** the local backup/restore drill script and its runbook (ADR-0068, `docs/runbooks/backup-and-restore.md`).
  - [x] **D7-4 Observability:** the §96 dashboards and alerts (ADR-0069, `docs/runbooks/observability.md`).
  - [x] **D7-5 Acceptance:** the §107 golden path on the mock with the simulator, and the §105 checklist status recorded (ADR-0070, `backend/api/tests/test_golden_path.py`, `docs/acceptance/prd-105.md`). The whole-build gate (all 12 jobs of `scripts/ci-local.sh`) passed on 2026-12-31. The sign-in browser suite (CI job `e2e-auth`), which that script does not run, passed the same day; `hv whole-path` has replaced its `golden-path.spec.ts` (ADR-0165).
  - [x] **D7-6 Support tools:** an interview's technical history, the app's log sent by the candidate after they read it and agreed, and a support flow with its runbook (MASTER §14 SP-23, PRD Phase 11; ADR-0174, `docs/runbooks/support.md`). Done 2027-01-02.

## 7. Checkpoints

| Checkpoint | What shows it |
|---|---|
| **CP2** | A simulator persona completes a voice interview on the mock (C), with recording acknowledged (D2) and evaluation (C4). The desktop goes from login to "Ready" against the real candidate auth (A2 + B1). |
| **CP3** | Interviews, the portal, third-eye, live monitoring and reports: the §104 MVP end to end. |
| **CP4** | Coding, advanced proctoring, notifications and webhooks. |
| **CP5 + CP6 (automated)** | SSO/SCIM, ATS and public API, analytics, administration; the golden path and every CI gate green. |

- **Daily report.** The main session posts one: what merged, what's red, and which lane is at risk. A slipping lane drops to its next-lowest-priority part, never its P0 work.

## 8. Testing on this PC

Everything is built and tested on this PC. GitHub's Windows CI can compile and unit-test the desktop, but can't run it against real hardware.

**Setting up once:**
1. Keep this PC awake, Docker Desktop running, and Claude Code open in the repo.
2. Put `OPENROUTER_API_KEY`, `NEMOTRON_API_KEY` and `DEEPGRAM_API_KEY` in the local `.env`, add credit to the OpenRouter account, and check them with `uv run hv doctor` (ADR-0034).

**Each time you test** (in Git Bash, from `D:/Deva/Hirevion`):

```bash
git checkout main && git pull --ff-only     # or a part's branch, to test a PR before it merges
pnpm install && uv sync                     # after a part added dependencies
uv run hv up                                # databases, storage, mail, LiveKit (Docker)
uv run hv migrate && uv run hv seed-identity
uv run hv api                               # the API on 127.0.0.1:8000 (keep it running)
pnpm --filter @hirevion/recruitment-platform dev               # https://app.hirevion.localhost
pnpm --filter @hirevion/ai-interviewer-desktop tauri dev       # the candidate app
```

- **The AI:** set `HV_AI_PROFILE=mock` in `.env` for predictable runs, or `dev` to use OpenRouter (screening), Nemotron (interviews) and Deepgram (speech).
- **Email:** invitations, codes and resets arrive in Mailpit at http://127.0.0.1:8025.
- **Sign-in:** the seeded recruiter is `recruiter@acme.example.test`, and the password is `HV_SEED_PASSWORD` in `.env`.

**What to test, at each checkpoint** (each step builds on the one before):

| Checkpoint | Try this here |
|---|---|
| CP2 | Create a job, upload resumes and shortlist. Build a template and invite a candidate (A1). Set the candidate's password from the Mailpit email (A3). Sign in to the desktop app, run the system check with your webcam, and start an interview: talk to the AI voice, finish, and watch the upload drain. |
| CP3 | Pair your phone as the third eye (same Wi-Fi). Watch the interview live from the web app, with alerts as you look away or switch windows. Open the interview and proctoring reports and the review screen. |
| CP4 | A coding question (run and submit). Advanced proctoring (phone in view, a second person). Notification emails and webhook deliveries. |
| CP5/6 | SSO with the local Keycloak, administration pages, analytics, and the golden path from start to finish. |

**Reporting a problem:** add it under "Found in testing" below, on `main`, as `- [ ] <part id>: <what you did>, <what happened>, <what you expected>`. Each part's owner checks this list before starting its next part and fixes its own items first.

**After the build:** the hardware, phone, NVDA and live-vendor checks in section 1, plus the long-lead items in MASTER §17.

### Found in testing

- (none yet)

## 9. Deferrals recorded in code, so nothing is lost

- **A1 (SP-07a):** done (ADR-0020): the "Create interview" action, the candidates' Interview and Completed tabs, and interviews pinning a template version, its questions and its policy.
- **C2 (SP-09b):** done (ADR-0030): question time limits and follow-up rules are used live.
- **C6 (SP-16):** done (ADR-0033): the coding question's submission, its time limit and the AI review of the code. Runs and tests were removed by product-owner decision (2026-10-23). Left for B4: the desktop's text console (contract `coding.md`).
- **D3 (SP-13):** done (ADR-0040): the pairing check at `start`. Left for B4: the desktop's pairing screen, placement guide and third-eye status (contract "Changes", 2026-10-17).
- **C5 (SP-14):** `Conductor.note_proctor_event` fills §34's proctor summary and the CRITICAL-event reminder; `/ws/proctoring` and `/ws/recruiter`.
- **C5 (SP-14) and D5 (SP-22):** proctoring presets become editable policies.
- **A5 (SP-17):** done (ADR-0023): pipeline-board moves, all thirteen Candidate 360 tabs, the five reports, the review workspace and the hiring workflow. C6 (SP-16) filled the coding report and the Candidate 360 Coding tab; for SP-18: the `report.ready` notification; for SP-22: retention of `report_exports` and an audit-log viewer.
- **A4 (SP-18):** skipped by product-owner decision, 2026-10-25; built after all in C9 (webhooks C9-4, the notification centre C9-8). A1's scheduler loop stays.
- **D4 (SP-19):** MFA, moved from SP-02; done as D4-1 (ADR-0086). Open from it: an admin resetting another user's two-step sign-in, rotating `HV_MFA_KEY`, step-up by code. OIDC SSO done as D4-2 (ADR-0087). Open from it: a live Entra ID test (owner), a configuration page (none by the owner's choice, ADR-0079), single logout at the provider, rotating `HV_SSO_KEY`. SAML SSO done as D4-3 (ADR-0100). Open from it: live checks against Entra ID, Okta or ADFS (owner). Not built, by decision: signed AuthnRequests, encrypted assertions, IdP-initiated sign-in and SAML single logout. SCIM done as D4-4 (ADR-0101). Open from it: a live provider run (owner). Not built, by decision: bulk, sorting, ETags, `/Me`, a root `.search`, nested groups, the enterprise extension, and teams or access scope from SCIM. Passkeys and the SSO-only mode done as D4-5 (ADR-0102). Open from it: real authenticators (owner). Not built: attestation vetting, conditional mediation (passkey autofill), an admin removing another user's passkeys, and a web page for the SSO-only switch (ADR-0079).
- **D5 (SP-22):**
  - server-backed saved views;
  - a people search beyond 2,000 users;
  - usage pages and quota settings.
