import { Channel, invoke } from "@tauri-apps/api/core";
import type { NetworkRoom } from "../checks/network-media";
import type { SystemCheckPayload } from "../checks/payload";
import type { CheckResult } from "../checks/types";
import type { ProblemReport, ProblemSent } from "../help/problem";
import type { LiveThirdEye } from "../third-eye/pairing";
import type { ProctoringEventDraft } from "../vision/types";

/**
 * The Rust side of the app (`src-tauri/src/app`). The webview never holds a token or calls the
 * API itself: every call goes through these commands, which return only what the screens show
 * (master plan §6.4). A failed command rejects with a `CommandError`.
 */

/** Sent by the app when the window is asked to close during a live interview. */
export const CLOSE_REQUESTED_EVENT = "hv://close-requested";

export interface CommandError {
  code: string;
  detail?: string | null;
  /** Extra fields from the API's problem (e.g. `minimum_version`, `attempts_left`). */
  extra?: Record<string, unknown>;
}

export interface AppInfo {
  version: string;
  channel: string;
  arch: string;
  os: string;
  debug: boolean;
  /** The debug-only stub backend. */
  stub: boolean;
  /** Debug builds only: the eye check reads canned looks, on the stub (C8-16) or in the chaos
   * drills' fake camera against the real API (`HV_DESKTOP_STUB_GAZE=1`, B5). */
  canned_gaze: boolean;
}

export interface ReleaseState {
  status: "ok" | "update-available" | "update-required";
  latest_version?: string | null;
  minimum_version?: string | null;
  download_url?: string | null;
}

/** What the update download reports (`src-tauri/src/app/update.rs`). */
export type UpdateProgress =
  | { event: "downloading"; downloaded: number; total: number | null }
  | { event: "installing" };

export interface UpdateOutcome {
  /** `installed` is only seen where the installer returns; on Windows the app restarts. */
  status: "up-to-date" | "installed";
  version: string | null;
}

export interface Candidate {
  id: string;
  name: string;
  email: string;
  locale: string;
}

export interface Organization {
  id: string;
  name: string;
  support_email: string | null;
  /** The brand candidates see (ADR-0060); absent from an older API. */
  brand?: { name: string; accent_color: string; logo_url: string | null } | null;
  /** The logo as a `data:` URL the app fetched; absent without a logo. */
  logo_data?: string | null;
}

export interface InterviewSummary {
  id: string;
  job_title: string;
  status: string;
  starts_at: string;
  expires_at: string;
  duration_minutes: number;
  third_eye: "off" | "optional" | "required";
  proctoring_level: string;
  coding: boolean;
  /** What the candidate may do now (one attempt, C8-9): decided by the server. */
  attempt: "available" | "not_open" | "reconnect" | "elsewhere" | "needs_app";
  /** While interrupted: when the one reconnect's window closes. */
  reconnect_until: string | null;
  /** The page where the candidate chooses its time first (ADR-0122), until `expires_at`. */
  choose_time_at?: string | null;
}

export interface Profile {
  candidate: Candidate;
  organization: Organization;
  interviews: InterviewSummary[];
}

export type SignInResult =
  | ({ status: "ok" } & Profile)
  | { status: "code_required"; challenge_id: string; sent_to: string };

export interface ChecksSubmitted {
  id: string;
  passed: boolean;
  failed_mandatory: string[];
}

export function isCommandError(value: unknown): value is CommandError {
  return (
    typeof value === "object" && value !== null && typeof (value as CommandError).code === "string"
  );
}

export const commands = {
  appInfo: () => invoke<AppInfo>("app_info"),
  releaseCheck: () => invoke<ReleaseState>("release_check"),
  /**
   * Checks for a newer signed release, downloads it (reporting progress), verifies it against
   * the key built into the app and installs it. Windows restarts the app when it succeeds.
   */
  updateInstall: (onProgress: (progress: UpdateProgress) => void) => {
    const channel = new Channel<UpdateProgress>();
    channel.onmessage = onProgress;
    return invoke<UpdateOutcome>("update_install", { onProgress: channel });
  },
  /** Sends a webview error to crash reporting (a no-op unless this build has a GlitchTip DSN). */
  crashReport: (error: { kind: string; message: string; stack: string | null }) =>
    invoke<null>("crash_report", { error }),
  signIn: (email: string, password: string) => invoke<SignInResult>("sign_in", { email, password }),
  verifyCode: (challengeId: string, code: string) =>
    invoke<SignInResult>("verify_code", { challengeId, code }),
  resendCode: (challengeId: string) => invoke<null>("resend_code", { challengeId }),
  signOut: () => invoke<null>("sign_out"),
  /** Closing the window asks the page first while `live` (the app's close guard). */
  closeGuardLive: (live: boolean) => invoke<null>("close_guard_live", { live }),
  /** The page got `CLOSE_REQUESTED_EVENT` and is asking the candidate. */
  closeGuardAnswered: () => invoke<null>("close_guard_answered"),
  profile: () => invoke<Profile>("profile"),
  nativeChecks: () => invoke<CheckResult[]>("native_checks"),
  screenCaptureProbe: () => invoke<CheckResult>("screen_capture_probe"),
  /** The running apps to close before Start, matched with the interview's own rules. */
  appsToClose: (rules: AppRules) => invoke<AppsToClose>("apps_to_close", { rules }),
  apiRoundTrip: () => invoke<{ rtt_ms: number }>("api_round_trip"),
  /** A short timed upload of random bytes to our API, which counts and drops them (Q19). */
  networkUpload: (interviewId: string) =>
    invoke<{ mbps: number; bytes: number; elapsed_ms: number }>("network_upload", { interviewId }),
  /** A room of its own for the sound test; nulls when the server has no media server. */
  networkRoom: (interviewId: string) => interviewRequest<NetworkRoom>(interviewId, "network_room"),
  /** The most the recordings may upload during the interview; `null` lifts the limit (Q136). */
  recordingUploadLimit: (kbps: number | null) => invoke<null>("recording_upload_limit", { kbps }),
  submitChecks: (interviewId: string, payload: SystemCheckPayload) =>
    interviewRequest<ChecksSubmitted>(interviewId, "system_checks", payload),
  briefing: (interviewId: string) => interviewRequest<Briefing>(interviewId, "briefing"),
  /** Holds the interview in another language, where the recruiter lets the candidate choose
   * (ADR-0161); answers the briefing in that language. */
  chooseLanguage: (interviewId: string, language: string) =>
    interviewRequest<Briefing>(interviewId, "briefing_language", { language }),
  consents: (interviewId: string, body: ConsentBody) =>
    interviewRequest<ConsentResult>(interviewId, "consents", body),
  /** The candidate's photo or ID photo, or a still during the interview (ADR-0162); answers what
   * is still to do. */
  identityPhoto: (interviewId: string, body: IdentityPhotoBody) =>
    interviewRequest<IdentityAsked>(interviewId, "identity_photo", body),
  /** They show who they are to a person instead of taking the photos. */
  identityOtherWay: (interviewId: string) =>
    interviewRequest<IdentityAsked>(interviewId, "identity_other_way"),
  requestAccommodations: (interviewId: string, kinds: AccommodationKind[], note: string) =>
    interviewRequest<{ id: string; status: string }>(interviewId, "accommodations", {
      kinds,
      note,
    }),
  /** The first start sends the check and the consent; a rejoin sends neither (C8-9). */
  start: (interviewId: string, systemCheckId?: string, consentId?: string) =>
    interviewRequest<StartResult>(
      interviewId,
      "start",
      systemCheckId && consentId ? { system_check_id: systemCheckId, consent_id: consentId } : {},
    ),
  session: (interviewId: string) =>
    interviewRequest<{ state: InterviewState }>(interviewId, "session"),
  complete: (interviewId: string, reason: "finished" | "candidate_ended") =>
    interviewRequest<{ status: string }>(interviewId, "complete", { reason }),
  /** The phone step's code: kept for a phone already in place unless `replace` (contract
   * third-eye.md); Rust issues it with the session token and draws the QR code. */
  thirdEyePair: (interviewId: string, replace: boolean) =>
    invoke<PairingView>("third_eye_pair", { interviewId, replace }),
  /** The third eye's heartbeat value during the interview (`null` when nothing watches it). */
  thirdEyeLive: () => invoke<LiveThirdEye | null>("third_eye_live"),
  /** The pairing's status (read every 2 s while the phone step is open). */
  thirdEyeStatus: (interviewId: string) => invoke<PairingView>("third_eye_status", { interviewId }),
  /** C8-3: a hidden, watch-only token for the phone's picture; `null` in stub mode. */
  thirdEyePreview: (interviewId: string) =>
    invoke<PhonePreviewAccess | null>("third_eye_preview", { interviewId }),
  /** C8-3: the confirmed placement, with the desktop check's scores. */
  thirdEyePlacement: (interviewId: string, person: number, laptop: number) =>
    invoke<null>("third_eye_placement", { interviewId, person, laptop }),
  /** Tells the server what this copy of the app is; rejects with `app-outdated` or
   * `app-not-verified` when it won't begin an interview with it (ADR-0115). */
  appCheck: (interviewId: string) => invoke<null>("app_check", { interviewId }),
  /** The open coding question with its starter code and last draft (contract coding.md). */
  coding: (interviewId: string) =>
    interviewRequest<{ question: CodingQuestion | null }>(interviewId, "coding"),
  /** Saves the console's text as the question's draft (`POST /workspace`, kind `code`). */
  saveCode: (interviewId: string, questionId: string, language: string, content: string) =>
    interviewRequest<null>(interviewId, "workspace", {
      question_id: questionId,
      kind: "code",
      language,
      content,
    }),
  /** Runs the code on the question's examples, in the server's sandbox (ADR-0141). */
  runCode: (interviewId: string, questionId: string, language: string, code: string) =>
    interviewRequest<CodeRun>(interviewId, "coding_run", {
      question_id: questionId,
      language,
      code,
    }),
  /** The question's one submission; the answer carries the interview's next state. */
  submitCode: (interviewId: string, questionId: string, language: string, code: string) =>
    interviewRequest<{ submission: CodeSubmission; state: InterviewState }>(
      interviewId,
      "coding_submit",
      { question_id: questionId, language, code },
    ),
  /** The console's integrity events: kinds, times and lengths, never text or keystrokes. */
  codingTelemetry: (interviewId: string, questionId: string, events: CodingTelemetryEvent[]) =>
    interviewRequest<{ accepted: number }>(interviewId, "coding_telemetry", {
      question_id: questionId,
      events,
    }),
  /** Live help (ADR-0116): the candidate's latest request and what was written. */
  help: (interviewId: string) => interviewRequest<HelpAnswer>(interviewId, "help"),
  /** Asks a person of the hiring team; a running interview waits. */
  askForHelp: (interviewId: string, reason: HelpReason, note: string) =>
    interviewRequest<HelpAnswer>(interviewId, "help_ask", {
      reason,
      note: note || null,
      pause: true,
    }),
  writeForHelp: (interviewId: string, text: string) =>
    interviewRequest<HelpAnswer>(interviewId, "help_message", { text }),
  /** No more help is needed: a waiting interview goes on. */
  closeHelp: (interviewId: string) => interviewRequest<HelpAnswer>(interviewId, "help_close"),
  /** The candidate is ready to go on; the conversation stays open. */
  continueInterview: (interviewId: string) =>
    interviewRequest<HelpAnswer>(interviewId, "help_continue"),
  /** The app's own log, personal data removed: what the candidate reads before sending it. */
  problemLog: () => invoke<string>("problem_log"),
  /** Sends a technical problem with the log the candidate read and agreed to send (ADR-0174). */
  reportProblem: (interviewId: string, report: ProblemReport) =>
    interviewRequest<ProblemSent>(interviewId, "problem_report", report),
  /** Starts the proctor session, the native monitor and recording; safe to call again. `records` is
   * the interview state's own list: Rust never captures a screen that isn't on it. */
  servicesStart: (interviewId: string, records: readonly Recorded[] | null) =>
    invoke<ServicesStarted>("services_start", { interviewId, records }),
  /** Ends monitoring and screen recording; the rest of the recording uploads in the background. */
  servicesStop: () => invoke<null>("services_stop"),
  /** Writes why a part of the interview's protection failed to the app's log (C8-15). */
  serviceProblem: (part: string, reason: string) =>
    invoke<null>("service_problem", { part, reason }),
  /** The camera and microphone in use, by label; `null` for one that isn't capturing. */
  proctoringSetDevices: (camera: string | null, mic: string | null) =>
    invoke<null>("proctoring_set_devices", { camera, mic }),
  /** A camera event from the face module; Rust numbers it and sends it with the others. */
  proctoringEnqueue: (event: ProctoringEventDraft) => invoke<null>("proctoring_enqueue", { event }),
  /** One camera frame (JPEG) for Rust's snapshot request; Rust takes it only for a request it
   * made, and uploads it itself. */
  proctoringSnapshot: (requestId: string, jpeg: Uint8Array) =>
    invoke<null>("proctoring_snapshot", jpeg, { headers: { "x-hv-request-id": requestId } }),
};

/** What `services_start` reports: which parts run, and which didn't start (try again). */
export interface ServicesStarted {
  proctoring: boolean;
  monitoring: boolean;
  recording: boolean;
  screen: boolean;
  /** The proctor policy's `thresholds` and `accommodations`, for the camera analysis. */
  policy: { thresholds?: Record<string, unknown>; accommodations?: string[] } | null;
  problems: { part: "proctoring" | "recording"; code: string }[];
}

/** Events Rust sends the webview while the services run. */
export const SERVICES_EVENTS = {
  /** The server won't take a camera or microphone track (payload: the track name). */
  trackRefused: "hv:track-refused",
  /** The services are stopping: stop recording the camera and microphone. */
  stopMedia: "hv:stop-media",
  /** The server wants a camera picture (payload: `{ request_id }`): send one frame back. */
  snapshotRequest: "hv:snapshot-request",
} as const;

/** The interview calls (contract interview-session), made by Rust with the session token. */
export type InterviewAction =
  | "briefing"
  | "briefing_language"
  | "system_checks"
  | "network_room"
  | "consents"
  | "identity_photo"
  | "identity_other_way"
  | "accommodations"
  | "start"
  | "session"
  | "workspace"
  | "complete"
  | "coding"
  | "coding_run"
  | "coding_submit"
  | "coding_telemetry"
  | "help"
  | "help_ask"
  | "help_message"
  | "help_close"
  | "help_continue"
  | "problem_report";

function interviewRequest<T>(interviewId: string, action: InterviewAction, body?: unknown) {
  return invoke<T>("interview_request", { interviewId, action, body: body ?? null });
}

export const CONSENT_PURPOSES = [
  "camera",
  "microphone",
  "screen",
  "audio",
  "video",
  "third_eye",
  "identity_photo",
  "identity_document",
  "transcript",
  "coding_activity",
  "system_telemetry",
  "proctoring_events",
  "ai_evaluation",
] as const;
export type ConsentPurpose = (typeof CONSENT_PURPOSES)[number];

export const ACCOMMODATION_KINDS = [
  "extended_time",
  "breaks",
  "assistive_technology",
  "relaxed_gaze",
  "third_eye_waiver",
] as const;
export type AccommodationKind = (typeof ACCOMMODATION_KINDS)[number];

/** A language an interview can be held in, with its name in that language itself. */
export interface InterviewLanguage {
  code: string;
  name: string;
  own_name: string;
}

export interface Briefing {
  /** What the interview is held in (ADR-0161). Missing from an older server: English. */
  language?: InterviewLanguage;
  /** What the candidate may still choose; empty when the recruiter set the language. */
  language_choices?: InterviewLanguage[];
  instructions: string[];
  mandatory_checks: string[];
  notice: {
    version: string;
    /** What the data is collected for: each is agreed to by itself (ADR-0128). */
    groups: { key: string; title: string; text: string }[];
    /** `required: false`: the candidate may say no and still take the interview. */
    items: { purpose: ConsentPurpose; group: string; text: string; required: boolean }[];
    /** What they can do about their data, and whom to write to. */
    rights: string[];
    /** The policies as they are now, in Markdown: read inside the app. */
    policies: { key: string; title: string; version: string; body: string }[];
    /** What they said no to when they last answered. */
    declined: ConsentPurpose[];
  };
  accommodations: { requested: string[]; approved: string[] };
  /** How many days the company keeps the recordings and the report (C8-43). Missing from an
   * older server: the page then says nothing about it. */
  kept_days?: { recordings: number; report: number };
  /** The photos to take before Start (ADR-0162). Missing from an older server: none. */
  identity_check?: IdentityAsked;
  third_eye: "off" | "optional" | "required";
  /** The blocked and allowed app rules (proctoring.md), or null when apps aren't checked. */
  app_rules?: AppRules | null;
  /** Whether Start waits for the running apps to close (`close`) or may go on with them open
   * (`allow`, a test server; never production). Missing from a server before C8-29: `close`. */
  open_apps?: OpenApps;
}

export type OpenApps = "close" | "allow";

export type IdentityDocument =
  | "driving_licence"
  | "voter_id"
  | "pan_card"
  | "passport"
  | "other"
  | "aadhaar";

/** What the interview asks for to see who takes it, and what has arrived (ADR-0162). */
export interface IdentityAsked {
  mode: "off" | "photo" | "photo_and_id";
  /** The IDs to offer, in this order. */
  documents: IdentityDocument[];
  taken: ("face" | "document" | "start" | "middle" | "end")[];
  other_way: boolean;
}

export interface IdentityPhotoBody {
  kind: "face" | "document" | "start" | "middle" | "end";
  /** A JPEG in base64, at most 700 KB before that. */
  image: string;
  document_type?: IdentityDocument;
  /** Whether the candidate covered the number on the ID. */
  covered?: boolean;
  quality?: { brightness?: number; sharpness?: number; faces?: number };
}

/** proctoring.md's `app_rules`, passed back to Rust as they came. */
export interface AppRules {
  blocked: unknown[];
  allowed: unknown[];
}

/** One running app, once however many processes it runs (ADR-0046). */
export interface AppToClose {
  name: string;
  window_title: string | null;
  /** The blocked rule's category, for a blocked app. */
  category: string | null;
}

export interface AppsToClose {
  /** Blocked by the interview's policy and showing a window: Start waits until they are closed. */
  blocked: AppToClose[];
  /** Blocked but without a window (a service, a tray app): reported, never a gate. */
  background: AppToClose[];
  /** Other apps with a window: closing them is advised. */
  open: AppToClose[];
}

export interface ConsentBody {
  notice_version: string;
  items: { purpose: ConsentPurpose; accepted: boolean }[];
}

export interface ConsentResult {
  id: string;
  complete: boolean;
  missing: string[];
}

export interface Question {
  id: string;
  index: number;
  text: string;
  type: string;
  time_limit_seconds: number | null;
  workspace: "none" | "code";
  languages: string[];
}

export const HELP_REASONS = ["sound", "camera", "computer", "interview", "other"] as const;
export type HelpReason = (typeof HELP_REASONS)[number];

/** One message between the candidate and the hiring team. */
export interface HelpMessage {
  id: string;
  sender: "candidate" | "team";
  /** Who of the hiring team wrote it. */
  author: string | null;
  text: string;
  sent_at: string;
}

export interface HelpRequest {
  id: string;
  status: "waiting" | "seen" | "answered" | "closed";
  reason: HelpReason;
  created_at: string;
  messages: HelpMessage[];
  /** Nobody has answered in time: say who else to write to. */
  overdue: boolean;
  waiting_until: string | null;
}

/** `GET /interviews/{id}/help` (contract interview-session). */
export interface HelpAnswer {
  help: HelpRequest | null;
  company: string;
  support_email: string | null;
  waiting_until: string | null;
}

export type VoiceState =
  | "listening"
  | "thinking"
  | "speaking"
  | "waiting"
  | "paused"
  | "ended"
  | "error";

export interface InterviewState {
  status: string;
  remaining_seconds: number;
  question: Question | null;
  voice: VoiceState;
  stage: string;
  message: string | null;
  notice: { kind: string; id?: string; text?: string } | null;
  /** The interview waits for a person's help, its clock stopped, until then at most (ADR-0116). */
  waiting_until?: string | null;
  /** No interviewer has come yet, or the one before crashed; the clock stands still (ADR-0166). */
  interviewer_away?: boolean;
  third_eye?: string;
  /** What this interview records, after what the candidate refused (ADR-0128). A server from before
   * this leaves it out and records everything. */
  records?: Recorded[];
  /** Three stills are sent for the person who compares them (ADR-0162). */
  identity_stills?: boolean;
  started_at?: string | null;
  deadline_at?: string | null;
  workspace?: string;
}

/** One kind of recording: the screens, the camera's video, or the microphone. */
export type Recorded = "screen" | "camera" | "mic";

export interface StartResult {
  livekit_url: string | null;
  room: string;
  participant_identity?: string;
  participant_token?: string;
  token_expires_at?: string;
  state: InterviewState;
}

/** `GET /interviews/{id}/coding`'s question (contract coding.md). */
export interface CodingQuestion {
  question_id: string;
  text: string;
  /** Some of python, javascript, typescript, sql, java, csharp, cpp, go: a label the candidate
   * picks. */
  languages: string[];
  starter_code: Record<string, string>;
  time_limit_seconds: number | null;
  asked_at: string;
  draft: { language: string; content: string; saved_at: string } | null;
  /** What the candidate may run their code on; empty when this interview doesn't run it. A server
   * from before this leaves it out. */
  examples?: CodeExample[];
}

/** An example of a coding question: what goes in and what should come out, as JSON. */
export interface CodeExample {
  name: string;
  args: string;
  expected: string;
}

export interface CodeExampleResult extends CodeExample {
  status:
    | "passed"
    | "wrong"
    | "error"
    | "timeout"
    | "memory"
    | "output"
    | "crashed"
    | "not_reached";
  got: string;
  error: string;
}

/** `POST /interviews/{id}/coding/runs`. `not_run` is never the candidate's fault. */
export interface CodeRun {
  status: "ran" | "compile_error" | "not_run";
  /** The compiler's words, when the code didn't start. */
  error: string;
  printed: string;
  examples: CodeExampleResult[];
}

export interface CodeSubmission {
  id: string;
  question_id: string;
  language: string;
  size: number;
  source: "submitted" | "time_limit" | "closed";
  submitted_at: string;
}

export type CodingTelemetryKind =
  | "typing_started"
  | "typing_stopped"
  | "paste"
  | "copy"
  | "cut"
  | "focus"
  | "blur";

/** One integrity event. `chars` (paste, copy and cut only) is a length: never the text. */
export interface CodingTelemetryEvent {
  kind: CodingTelemetryKind;
  at: string;
  chars?: number;
}

/** The phone step's pairing (Rust's view of contract third-eye.md). */
export interface PairingView {
  pairing_id: string;
  status: string;
  /** Only for a code that was just issued: an SVG path in a `size`×`size` view box. */
  qr: { size: number; path: string } | null;
  /** The code's link, for typing on the phone when the camera can't scan. */
  link: string | null;
  expires_at: string | null;
  device: string | null;
}

/** `POST /third-eye/pairings/{id}/preview`: watch `phone_identity`'s camera in the room. */
export interface PhonePreviewAccess {
  livekit_url: string;
  token: string;
  phone_identity: string;
}
