import { grabJpeg } from "../interview/frame";
import { SERVICES_EVENTS } from "../native/commands";
import type { ProctoringEventDraft } from "../vision/types";
import { sendBlob } from "./blob";
import type { Bus } from "./bus";
import { hex, sha256 } from "./crypto";
import {
  type EventDraft,
  type EventStore,
  EventUploader,
  type Health,
  type ProctorPolicy,
  type SnapshotRequest,
} from "./event-queue";
import { failure } from "./failure";
import { FocusWatch, type Presence } from "./focus-watch";
import type { ScreenShare } from "./screen-share";
import type { BrowserSession } from "./session";
import type { ThirdEye } from "./third-eye";

/**
 * The monitoring a page can do: whether the candidate is on it, how many screens there are where
 * the browser tells, the camera, the microphone and the shared screen. What it can't look at it
 * never reports; the server says so in the recruiter's report (ADR-0164).
 */

export interface MonitorDeps {
  session: BrowserSession;
  events: EventStore;
  bus: Bus;
  share: ScreenShare;
  thirdEye: ThirdEye;
  fetch: typeof fetch;
  now: () => number;
  sleep: (ms: number, signal?: AbortSignal) => Promise<void>;
  appVersion: string;
  presence: () => Presence;
  /** `screen.isExtended`; null where the browser doesn't tell. */
  secondScreen: () => boolean | null;
  capturing: () => boolean;
}

/** While the camera opens at the start, "off" would be read as a disconnection. */
const GRACE_MS = 20_000;
const LOOK_MS = 1_000;
const FLUSH_MS = 5_000;
/** The face module's own events: nothing else is taken from the page's screens. */
const CAMERA_EVENTS = new Set([
  "FACE_ABSENT",
  "MULTIPLE_FACES",
  "FACE_TOO_FAR",
  "FACE_TOO_CLOSE",
  "GAZE_DEVIATION",
  "CAMERA_OBSTRUCTED",
  "PHONE_DETECTED",
  "UNEXPECTED_PERSON_DETECTED",
  "GAZE_CALIBRATED",
  "GAZE_CALIBRATION_FAILED",
]);

export class Monitor {
  private readonly focus: FocusWatch;
  private readonly timer: ReturnType<typeof setInterval>;
  private readonly unwatchPhone: () => void;
  private readonly openedAt: number;
  private readonly labels: Record<"camera" | "mic", string | null | undefined> = {
    camera: undefined,
    mic: undefined,
  };
  private twoScreens = false;

  private constructor(
    private readonly deps: MonitorDeps,
    readonly interviewId: string,
    readonly policy: ProctorPolicy,
    private readonly uploader: EventUploader,
  ) {
    this.openedAt = deps.now();
    this.focus = new FocusWatch(policy.thresholds);
    this.unwatchPhone = deps.thirdEye.watch(interviewId);
    this.timer = setInterval(() => this.look(), LOOK_MS);
    this.look();
  }

  static async open(deps: MonitorDeps, interviewId: string): Promise<Monitor> {
    const { session } = deps;
    const policy = await session.forInterview<ProctorPolicy>(
      interviewId,
      "POST",
      "proctoring/session",
      { body: { interview_id: interviewId, app_version: deps.appVersion } },
    );
    const id = policy.proctor_session_id;
    let monitor: Monitor | null = null;
    const uploader = await EventUploader.open(
      {
        store: deps.events,
        send: (events) =>
          session.forInterview(interviewId, "POST", "proctoring/events", {
            body: { proctor_session_id: id, events },
          }),
        beat: (body) =>
          session.forInterview(interviewId, "POST", "proctoring/heartbeat", {
            body: { proctor_session_id: id, ...body },
          }),
        health: () => monitor?.health() ?? starting(),
        onSnapshot: (request) => monitor?.snapshot(request),
        sleep: deps.sleep,
      },
      policy,
    );
    monitor = new Monitor(deps, interviewId, policy, uploader);
    uploader.run();
    return monitor;
  }

  /** The camera and microphone in use, by label; null for one that has ended. */
  setDevices(camera: string | null, mic: string | null): void {
    for (const [kind, now, name] of [
      ["camera", camera, "CAMERA"],
      ["mic", mic, "MIC"],
    ] as const) {
      const before = this.labels[kind];
      this.labels[kind] = now;
      if (before === undefined || (before === null) === (now === null)) continue;
      this.report({
        event: `${name}_${now === null ? "DISCONNECTED" : "RECONNECTED"}`,
        source: "native",
        details: { device_name: now ?? before, active: true },
      });
    }
  }

  async cameraEvent(event: ProctoringEventDraft): Promise<void> {
    if (!CAMERA_EVENTS.has(event.event) || event.source !== "camera") {
      throw failure("invalid-event", "not a camera event");
    }
    const { event: name, started_at, duration_ms, confidence, details } = event;
    await this.uploader.append({
      event: name,
      source: "camera",
      started_at,
      duration_ms: duration_ms ?? null,
      confidence: confidence ?? 1,
      details: { ...details },
    });
  }

  screenStopped(reason: string): void {
    this.report({
      event: "SCREEN_CAPTURE_STOPPED",
      source: "screen",
      details: { track: "screen-1", reason },
    });
  }

  /** The page's answer to a camera picture the server asked for. */
  async sendPicture(
    requestId: string,
    kind: SnapshotRequest["kind"],
    jpeg: Uint8Array<ArrayBuffer>,
  ): Promise<void> {
    const slot = await this.deps.session.forInterview<{
      upload_url: string;
      headers: Record<string, string>;
    }>(this.interviewId, "POST", "proctoring/evidence-uploads", {
      body: {
        proctor_session_id: this.policy.proctor_session_id,
        kind,
        request_id: requestId,
        content_type: "image/jpeg",
        bytes: jpeg.length,
        sha256: hex(await sha256(jpeg)),
      },
    });
    const { fetch, now, sleep } = this.deps;
    // One small picture: it needn't wait for the recordings' pace.
    await sendBlob(
      { fetch, now, sleep, limitKbps: () => null },
      slot.upload_url,
      slot.headers,
      jpeg,
    );
  }

  /** Ends the monitoring; what is queued has five seconds to arrive. */
  async stop(): Promise<void> {
    clearInterval(this.timer);
    this.unwatchPhone();
    for (const draft of this.focus.finish(this.serverNow())) this.append(draft);
    await this.uploader.stop(FLUSH_MS);
  }

  private health(): Health {
    const opening = this.deps.now() - this.openedAt < GRACE_MS;
    const word = (label: string | null | undefined) =>
      label === undefined && opening ? "starting" : label ? "on" : "off";
    // A device without a name is still a device in use.
    const device = (label: string | null | undefined) => (label === "" ? "on" : word(label));
    return {
      camera: device(this.labels.camera),
      mic: device(this.labels.mic),
      screen: this.deps.capturing() ? "capturing" : opening ? "starting" : "stopped",
      third_eye: this.deps.thirdEye.current() ?? "not_required",
      displays: this.deps.secondScreen() ? 2 : 1,
    };
  }

  /** Once a second: where the candidate is, and how many screens there are. */
  private look(): void {
    const now = this.serverNow();
    for (const draft of this.focus.changed(this.deps.presence(), now)) this.append(draft);
    for (const draft of this.focus.tick(now)) this.append(draft);
    const two = this.deps.secondScreen() ?? false;
    if (two === this.twoScreens) return;
    const first = now - this.openedAt < LOOK_MS;
    this.twoScreens = two;
    this.report({
      event: "EXTERNAL_DISPLAY_CHANGE",
      source: "native",
      details: {
        change: two ? (first ? "present_at_start" : "connected") : "disconnected",
        display_count: two ? 2 : 1,
        previous_count: two ? 1 : 2,
        single_display: this.policy.single_display,
        severity_hint: two && this.policy.single_display ? "critical" : "warning",
        seen_by: "browser",
      },
    });
  }

  private snapshot(request: SnapshotRequest): void {
    if (request.kind === "camera") {
      this.deps.bus.emit(SERVICES_EVENTS.snapshotRequest, { request_id: request.request_id });
      return;
    }
    const shared = this.deps.share.current;
    if (!shared) return;
    void grabJpeg(shared.track)
      .then((jpeg) => this.sendPicture(request.request_id, "screen", new Uint8Array(jpeg)))
      .catch((error) => console.warn("proctoring: the screen's picture", error));
  }

  private report(draft: Omit<EventDraft, "started_at">): void {
    this.append({
      confidence: 1,
      ...draft,
      started_at: new Date(this.serverNow()).toISOString(),
    });
  }

  private append(draft: EventDraft): void {
    void this.uploader
      .append(draft)
      .catch((error) => console.warn("proctoring: an event couldn't be kept", error));
  }

  private serverNow(): number {
    return this.deps.session.api.nowMs();
  }
}

const starting = (): Health => ({
  camera: "starting",
  mic: "starting",
  screen: "starting",
  third_eye: "not_required",
  displays: 1,
});
