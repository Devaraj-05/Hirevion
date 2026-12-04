# Architecture decision records

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-monorepo-and-toolchains.md) | One monorepo with uv, pnpm and Cargo workspaces | Accepted |
| [0002](0002-ai-vendors-openai-deepgram.md) | OpenAI and Deepgram APIs for all AI, from day one | Accepted, amended by 0003 |
| [0003](0003-gemini-for-development.md) | Gemini for development and testing, OpenAI for production | Accepted, amended by 0011; development superseded by 0034 |
| [0004](0004-local-stack.md) | Local Docker stack | Accepted |
| [0005](0005-voice-latency.md) | Voice pipeline and measured latency | Accepted |
| [0006](0006-screen-capture.md) | Screen capture and H.264 segment recording | Accepted |
| [0007](0007-webview-media.md) | Camera and microphone recording and face detection in WebView2 | Accepted |
| [0008](0008-livekit-phone-networking.md) | Third-eye phone and desktop on self-hosted LiveKit (local development) | Accepted |
| [0009](0009-tenancy-and-data-foundations.md) | Tenancy, audit log and outbox on PostgreSQL | Accepted |
| [0010](0010-api-conventions.md) | API conventions: problems, pagination, idempotency, rate limits, clock, telemetry, client | Accepted |
| [0011](0011-storage-ai-metering.md) | Blob storage, the AI provider layer and metering | Accepted |
| [0012](0012-web-app-architecture.md) | The web app: one Next.js app for both hosts, guarded routes and a shared design system | Accepted |
| [0013](0013-sign-in-and-sessions.md) | Sign-in and sessions: server-side sessions, the lookup role, CSRF and email | Accepted |
| [0014](0014-organizations-and-access.md) | Organisations and access: custom roles, guards, step-up, scope and the platform | Accepted |
| [0015](0015-jobs-and-documents.md) | Jobs and documents: one documents table, stream workers, verified extraction | Accepted |
| [0016](0016-screening-and-ranking.md) | Screening and ranking: weighted factors, verified evidence, blind by default | Accepted |
| [0017](0017-interview-configuration.md) | Interview configuration: versioned questions and templates, AI drafts for review | Accepted |
| [0018](0018-desktop-device-keys-and-tokens.md) | Desktop sign-in: device-bound keys, DPoP, and tokens kept out of the webview | Accepted |
| [0019](0019-desktop-packaging-and-updates.md) | Desktop packaging: per-user installers, a signed updater, development signing and crash reports | Accepted |
| [0020](0020-interviews-and-invitations.md) | Interviews and invitations: pinned policy, a lifecycle table, candidate accounts and a cross-tenant scheduler | Accepted |
| [0021](0021-candidate-desktop-auth.md) | Candidate desktop sign-in: DPoP-bound tokens, refresh families, new-device codes and a release registry | Accepted |
| [0022](0022-candidate-portal.md) | The candidate portal: its own cookies and origins, the invitation's link, §83's notices and candidate requests | Accepted |
| [0023](0023-reports-review-and-hiring-workflow.md) | Reports, review and the hiring workflow: one document for the web and the PDF, people's input kept beside the AI's, and a decision only a person makes | Accepted |
| [0030](0030-interview-engine.md) | The interview engine: a deterministic policy over a checkpointed state, one conductor for every turn | Accepted |
| [0031](0031-evaluation-and-governance.md) | Evaluation and AI governance: verified quotes, rubric-weighted scores, pinned versions and a gate | Accepted |
| [0032](0032-proctoring-engine.md) | The proctoring engine: the server decides, what it sees itself is the ground truth, and nothing a reviewer dismisses is deleted | Accepted |
| [0033](0033-coding-answers-without-execution.md) | Coding answers in a text console, reviewed by AI after the interview, never executed | Accepted |
| [0034](0034-ai-routing-openrouter-nemotron.md) | Development AI routed by task: OpenRouter screens, NVIDIA Nemotron interviews | Accepted |
| [0041](0041-design-notes-pad.md) | A plain-text notes pad for design questions, instead of a whiteboard | Accepted |
| [0040](0040-third-eye-and-egress.md) | The third eye: a single-use pairing, LiveKit's view as its status, and Egress files beside the desktop's tracks | Accepted |
| [0057](0057-proctoring-policy-editor-and-app-catalogue.md) | The organisation's proctoring policy (event weights, accommodations offered) merged under each interview's own; its own app rules, never by name alone; the platform's catalogue written only in its tenant | Accepted |
| [0058](0058-ai-configuration-usage-and-quotas.md) | Administration → AI shows what each route runs on (by name), use by purpose with models and prompt versions, and the monthly budget with an audited warning share; models stay per deployment; usage against quotas the platform sets per organisation in its tenant, recorded in both audit chains | Accepted |
| [0059](0059-audit-log-viewer.md) | The audit-log viewer: the organisation reads its own chain newest first with filters, checks it from the first entry, and exports a year at most (audited); the platform reads its own or any organisation's, and opening or exporting another's is recorded | Accepted |
| [0060](0060-organisation-branding.md) | Organisation branding: the name candidates see, an accent that carries white text at 4.5:1, and a PNG/JPEG/WebP logo recognised from its bytes, served publicly by its hash only while current; applied to emails and the recruiter shell, then the candidate surfaces | Accepted |
| [0061](0061-platform-health-and-security-settings.md) | Platform health from counts only (database, Valkey, storage, outbox age, AI failures, streams and dead letters; a definer function for cross-tenant aggregates); the deployment's security settings shown read-only | Accepted |
| [0062](0062-localisation-packs.md) | Localisation packs: one list of languages; the phone page's text, the interview instructions and notice, and per-language policies moved into packs; a test that every language has every pack with the same keys | Accepted |
| [0063](0063-public-api-and-api-keys.md) | The public API: organisation keys shown once and kept as SHA-256, looked up by public id, four read scopes, one 401 for every dead key, 600 a minute per key; read-only jobs, applications, interviews and results | Accepted |
| [0064](0064-ats-integrations.md) | ATS integrations: one neutral adapter interface, providers only in `integrations/adapters/` (a lint test), the custom REST adapter by field mapping, SSRF-safe HTTP, AES-GCM sealed credentials, an idempotent sync through external-id links that pushes each result once | Accepted |
| [0065](0065-vendor-ats-adapters.md) | Vendor ATS adapters, one module each behind the ADR-0064 interface, with contract tests on mocks of the documented APIs: Greenhouse (Harvest v1), Lever (Data API v1), SAP SuccessFactors (OData v2), Oracle Recruiting (HCM REST), Workday (REST, OAuth refresh) and iCIMS (Search and Workflows APIs); results written as notes as a named user; live certification pending sandbox credentials | Accepted |
| [0071](0071-coding-mode-and-subtitles.md) | Coding mode and subtitles: the AI reads a coding question and stops listening until Submit, so speech can't end it; the coding card shows only for coding or design questions; subtitles replace the scrolling transcript; a clarification repeats the question; every critical event has its own reminder | Accepted |
| [0072](0072-honest-interview-checks.md) | Honest checks: the face module fails only after 5 failed frames in a row or 15 s without one, restarts alone and clears its warning when back; every problem's reason goes to the app's log; face tracking is its own status item; the side camera says "Not connected" with no phone paired | Accepted |
| [0073](0073-eye-check-and-look-away-warning.md) | The eye check before Start: five points (four corners, then the centre), a click counted only with a clear face reading, the centre judged once and a failure flagged for the recruiter (`GAZE_CALIBRATED` / `GAZE_CALIBRATION_FAILED`); gaze judged against it; the candidate warned after 3 s looking away or out of view | Accepted |
| [0074](0074-no-start-with-background-apps.md) | No start with background apps: any app the look finds (blocked, background or open) holds Start back, enforced by the native start command (`apps-open`), with one warning and no names; a debug-only switch for testing | Accepted; amends 0046 |
| [0075](0075-a-picture-for-every-proctoring-event.md) | A picture for every proctoring event at WARNING or above: the webcam for the candidate and the room, the screen for the computer; one per event name every 30 s, 120 an interview | Accepted; amends 0048 |
| [0056](0056-retention-holds-and-data-subject-requests.md) | Retention per PRD §84 class with a sweep that respects legal holds and audits each deletion; a data-subject export walked from the schema; erasure under a step-up | Accepted |
| [0055](0055-analytics-and-kpis.md) | Analytics and KPIs counted on read within the dashboard's scope and filters, defined in one catalogue shown beside each figure; adverse impact by the four-fifths rule; CSV export, audited | Accepted |
| [0054](0054-proctoring-signals.md) | The other proctoring signals: the third eye's secondary screen, absence, hands, movement and moved phone; gaze and a phone on the desktop camera; both cameras correlated; a second voice and repetition; their precision, recall and false positives | Accepted |
| [0053](0053-interview-performance.md) | Interview performance: the question-plan worker holds no transaction across AI calls (a start waited a minute), the interviewer runs at above-normal priority (live audio first), and the screen stops re-blurring its cards on every camera frame and restyling per audio frame | Accepted |
| [0052](0052-three-column-interview-screen.md) | The interview screen in three columns: the coding area only when asked, the interviewer as a sphere moving with the real sound and both voices written live, the main and phone cameras with a watermark; a top bar with the interview, the time and End interview (confirmed); the phone adds a 180p simulcast layer | Accepted; coding column and transcript superseded by 0071 |
| [0051](0051-coding-decided-at-scheduling.md) | The recruiter decides the coding question when scheduling (on or off, languages, minutes, level); the template's, else the library's, else one written from the JD; asked before the final questions | Accepted |
| [0050](0050-prepared-distinct-interview-questions.md) | Each interview's questions are prepared from the JD and the resume (library first, then the AI per skill), checked and deduplicated by concept, text and meaning, at easy, medium and hard, sized to fill the time; the runtime never repeats, a template at most once per skill; top-ups instead of repeats; recruiters see them read-only | Accepted |
| [0049](0049-one-attempt-per-interview.md) | One attempt per interview: one reconnect within 2 minutes from the laptop that started it (DPoP key), the clock running, then completed as left early and evaluated; a taken interview refuses every step before it; the app offers no way back | Accepted |
| [0048](0048-evidence-pictures-in-the-analytics.md) | The evidence pictures (screen, webcam and phone camera at a detected event) in an interview's analytics, for the hiring team only, loaded on request; the CSP allows the storage origin for images | Accepted; amended by 0075 |
| [0047](0047-interview-analytics-dashboard.md) | One interview's analytics on the candidate page and the interview page: scores per skill and question, time per answer, PRD §59's speech measures and the integrity timeline; answers stored from their first speech | Accepted |
| [0046](0046-close-other-apps-and-the-process-list-at-the-start.md) | Before Start, the running apps the policy blocks must be closed (others advised), and the process list the interview starts with is saved whole as evidence | Accepted; amended by 0074 |
| [0045](0045-owner-run-fixes-no-repeats-neutral-voice-no-upload-wait.md) | No repeated questions, neutral acknowledgements and a spoken and written warning, an interviewer runner ready before the interview, and no wait after submitting | Accepted |
| [0044](0044-one-page-preparation-and-voice-only-interview.md) | One page before the interview, a voice-only interview screen that plays the interviewer and shows its words, and interviews that last their set time | Accepted; interview screen superseded by 0052 |
| [0043](0043-third-eye-vision-agent.md) | A server vision agent watches the third eye for a second person and phones, with a snapshot and a warning | Accepted |
| [0042](0042-third-eye-placement-check.md) | The third eye's placement check: the desktop shows the phone's picture and turns green only with the candidate and the whole laptop in view | Accepted |

New decisions copy [0000-template.md](0000-template.md) and take the next number.
