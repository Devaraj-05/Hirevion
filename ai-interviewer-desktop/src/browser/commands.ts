import type { AppInfo, AppsToClose, InterviewAction, Recorded } from "../native/commands";
import type { Codec, Container } from "../recording/formats";
import type { ProctoringEventDraft } from "../vision/types";
import { computerChecks, lookAtComputer, screenCheck } from "./checks";
import { ApiFailure, asCommandError, codeOf, failure } from "./failure";
import type { Journal } from "./journal";
import { measureUpload, PIECE_TIMEOUT_MS } from "./network-upload";
import type { Page } from "./page";
import type { Recordings } from "./recordings";
import type { ScreenShare } from "./screen-share";
import type { SegmentTrack } from "./segments";
import type { Services } from "./services";
import { type BrowserSession, checkInterviewId } from "./session";
import type { ThirdEye } from "./third-eye";

/**
 * Every command of `native/commands.ts`, answered in the browser: the same names, arguments and
 * answers as the desktop's Rust gives. `commands.test.ts` holds the two lists together.
 */

export type Args = Record<string, unknown> | Uint8Array | ArrayBuffer | number[];
export type Command = (args: Args, headers: Headers) => Promise<unknown>;

export interface Parts {
  about: { name: string; os: string };
  session: BrowserSession;
  recordings: Recordings;
  services: Services;
  share: ScreenShare;
  thirdEye: ThirdEye;
  page: Page;
  journal: Journal;
}

/** The interview calls (contract interview-session), as in `src-tauri/src/app/interview.rs`. */
export const INTERVIEW_ROUTES: Readonly<
  Record<InterviewAction, readonly [method: "GET" | "POST" | "PUT", path: string]>
> = {
  briefing: ["GET", "briefing"],
  briefing_language: ["PUT", "briefing/language"],
  system_checks: ["POST", "system-checks"],
  network_room: ["POST", "network-check/room"],
  consents: ["POST", "consents"],
  identity_photo: ["POST", "identity-photos"],
  identity_other_way: ["POST", "identity-other-way"],
  accommodations: ["POST", "accommodations"],
  start: ["POST", "start"],
  session: ["GET", "session"],
  workspace: ["POST", "workspace"],
  complete: ["POST", "complete"],
  coding: ["GET", "coding"],
  coding_run: ["POST", "coding/runs"],
  coding_submit: ["POST", "coding/submissions"],
  coding_telemetry: ["POST", "coding/telemetry"],
  help: ["GET", "help"],
  help_ask: ["POST", "help"],
  help_message: ["POST", "help/messages"],
  help_close: ["POST", "help/close"],
  help_continue: ["POST", "help/continue"],
  problem_report: ["POST", "problem-reports"],
};

const NO_APPS: AppsToClose = { blocked: [], background: [], open: [] };

function bytesOf(args: Args): Uint8Array<ArrayBuffer> {
  if (args instanceof Uint8Array || args instanceof ArrayBuffer || Array.isArray(args)) {
    return new Uint8Array(args);
  }
  throw failure("invalid-arguments", "this command takes bytes");
}

const TRACKS: readonly string[] = ["camera", "mic"];

export function createCommands(parts: Parts): Record<string, Command> {
  const { session, recordings, services, share, thirdEye, page, about, journal } = parts;
  const named = (args: Args) => args as Record<string, unknown>;
  const interviewOf = (args: Args) => checkInterviewId(named(args).interviewId);

  const interviewRequest = async (args: Args) => {
    const interviewId = interviewOf(args);
    const route = INTERVIEW_ROUTES[named(args).action as InterviewAction];
    if (!route) throw failure("invalid-action");
    const [method, path] = route;
    const body = named(args).body ?? undefined;
    const answer = await session
      .forInterview<unknown>(
        interviewId,
        method,
        `interviews/${interviewId}/${path}`,
        body === undefined ? {} : { body },
      )
      .catch((error: unknown) => {
        // Which call and the server's code: never what was sent or answered.
        journal.note(`api: ${String(named(args).action)} failed: ${codeOf(error)}`);
        throw error;
      });
    if (path.startsWith("briefing")) thirdEye.noteMode(interviewId, answer);
    if (path === "start" || path === "session") {
      thirdEye.noteMode(interviewId, (answer as { state?: unknown } | null)?.state);
    }
    return answer;
  };

  // What an earlier visit left is sent as soon as somebody is signed in.
  let resumed = false;
  const resume = async () => {
    resumed = true;
    await recordings.resumePending();
  };

  const commands: Record<string, Command> = {
    app_info: async (): Promise<AppInfo> => ({
      version: about.name,
      channel: "browser",
      arch: "",
      os: about.os,
      debug: false,
      stub: false,
      canned_gaze: false,
    }),
    // A page is always the released one: the server sent it just now.
    release_check: async () => ({ status: "ok" }),
    update_install: async () => ({ status: "up-to-date", version: null }),
    crash_report: async (args) => {
      const error = named(args).error as { kind?: unknown; message?: unknown } | undefined;
      journal.note(`page: ${String(error?.kind)}: ${String(error?.message)}`);
      return null;
    },
    problem_log: async () => journal.text(),
    sign_in: async (args) => {
      const result = await session.signIn(String(named(args).email), String(named(args).password));
      if (result.status === "ok") void resume();
      return result;
    },
    verify_code: async (args) => {
      const { challengeId, code } = named(args);
      const result = await session.verifyCode(String(challengeId), String(code));
      if (result.status === "ok") void resume();
      return result;
    },
    resend_code: (args) => session.resendCode(String(named(args).challengeId)),
    sign_out: () => session.signOut(),
    close_guard_live: async (args) => {
      page.setLive(named(args).live === true);
      return null;
    },
    close_guard_answered: async () => null,
    profile: async () => {
      const profile = await session.profile();
      if (!resumed) void resume();
      return profile;
    },
    native_checks: async () => computerChecks(await lookAtComputer(`${about.name}, ${about.os}`)),
    screen_capture_probe: () => screenCheck(share),
    // A page can't see other programs. Nothing is said to be closed: the server keeps "running
    // apps" as not checked.
    apps_to_close: async () => NO_APPS,
    api_round_trip: async () => ({ rtt_ms: await session.api.syncClock() }),
    network_upload: async (args) => {
      const interviewId = interviewOf(args);
      return measureUpload(session.api.roundTripMs, Date.now, async (bytes) => {
        try {
          await session.forInterview(
            interviewId,
            "POST",
            `interviews/${interviewId}/network-check/upload`,
            { bytes, timeoutMs: PIECE_TIMEOUT_MS },
          );
          return true;
        } catch (error) {
          const slow = error instanceof ApiFailure && error.detail?.includes("timed out");
          if (slow || codeOf(error) === "upload-too-slow") return false;
          throw error;
        }
      });
    },
    recording_upload_limit: async (args) => {
      const { kbps } = named(args);
      recordings.setLimit(typeof kbps === "number" ? kbps : null);
      return null;
    },
    interview_request: interviewRequest,
    third_eye_pair: (args) => thirdEye.pair(interviewOf(args), named(args).replace === true),
    third_eye_status: (args) => thirdEye.status(interviewOf(args)),
    third_eye_live: async () => thirdEye.current(),
    third_eye_preview: (args) => thirdEye.preview(interviewOf(args)),
    third_eye_placement: (args) =>
      thirdEye.placement(interviewOf(args), Number(named(args).person), Number(named(args).laptop)),
    // There is no released program to vouch for: the server doesn't ask a browser, and tells the
    // recruiter so.
    app_check: async () => null,
    services_start: (args) =>
      services.start(interviewOf(args), (named(args).records ?? null) as Recorded[] | null),
    services_stop: async () => {
      await services.stop();
      return null;
    },
    service_problem: async (args) => {
      console.warn("interview:", named(args).part, named(args).reason);
      journal.note(`services: ${String(named(args).part)}: ${String(named(args).reason)}`);
      return null;
    },
    proctoring_set_devices: async (args) => {
      const { camera, mic } = named(args);
      services.current.setDevices(camera as string | null, mic as string | null);
      return null;
    },
    proctoring_enqueue: async (args) => {
      await services.current.cameraEvent(named(args).event as ProctoringEventDraft);
      return null;
    },
    proctoring_snapshot: async (args, headers) => {
      const requestId = headers.get("x-hv-request-id");
      if (!requestId) throw failure("invalid-arguments", "no request id");
      await services.current.sendPicture(requestId, "camera", bytesOf(args));
      return null;
    },
    recording_clock: () => recordings.clock(),
    recording_store_segment: async (args, headers) => {
      const track = headers.get("x-hv-track") ?? "";
      if (!TRACKS.includes(track)) throw failure("invalid-segment", `bad track ${track}`);
      const stored = await recordings.keep(
        {
          track: track as SegmentTrack,
          seq: Number(headers.get("x-hv-seq")),
          startedAtMs: Number(headers.get("x-hv-started-at-ms")),
          durationMs: Number(headers.get("x-hv-duration-ms")),
          container: headers.get("x-hv-container") as Container,
          codec: headers.get("x-hv-codec") as Codec,
        },
        bytesOf(args),
      );
      return { track: stored.track, seq: stored.seq, bytes: stored.bytes, state: "pending" };
    },
  };
  // Whatever goes wrong reaches the screens as a `CommandError`, as over the desktop's bridge.
  return Object.fromEntries(
    Object.entries(commands).map(([name, command]) => [
      name,
      async (args: Args, headers: Headers) => {
        try {
          return await command(args, headers);
        } catch (error) {
          throw asCommandError(error);
        }
      },
    ]),
  );
}
