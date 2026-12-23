import type { Recorded, ServicesStarted } from "../native/commands";
import type { WebviewTrack } from "../recording/formats";
import type { MediaRecording, RecordingOptions } from "../recording/recorder";
import type { Calibration } from "../vision/calibration";
import type { VisionConfig } from "../vision/config";
import type { CameraEvent, FaceObservation, ProctoringEventDraft } from "../vision/types";
import { calibrationOf, eyeCheckEvent, type StoredEyeCheck } from "./eye-check-store";
import type { ServicePart } from "./health";

/** The camera and microphone the interview uses. */
export interface LocalTracks {
  camera: MediaStreamTrack | null;
  mic: MediaStreamTrack | null;
  /** The app opened them itself (no voice room), so it stops them at the end. */
  owned: boolean;
}

export interface FaceHandle {
  stop(): void;
}

export interface FaceStartOptions {
  config: VisionConfig;
  toServerIso: (monotonicMs: number) => string;
  onEvent: (event: CameraEvent) => void;
  /** The module has failed (C8-15: repeated failures, not one slow frame). */
  onError: (message: string) => void;
  /** It analyses frames again. */
  onRecovered: () => void;
  /** A passed eye check, against which gaze is judged (C8-16); null for the resting pose. */
  calibration: Calibration | null;
  /** Gaze is tracked for the candidate's look-away warning whatever the policy checks. */
  trackGaze: boolean;
  /** Each analysed frame (the look-away warning). */
  onObservation?: (observation: FaceObservation) => void;
}

/** What the controller needs from the outside, so a test can stand in for all of it. */
export interface ServicesDeps {
  servicesStart(interviewId: string, records: readonly Recorded[] | null): Promise<ServicesStarted>;
  servicesStop(): Promise<unknown>;
  setDevices(camera: string | null, mic: string | null): Promise<unknown>;
  enqueue(event: ProctoringEventDraft): Promise<unknown>;
  /** Server time minus this PC's time, in milliseconds. */
  clockOffsetMs(): Promise<number>;
  startRecording(stream: MediaStream, options: RecordingOptions): Promise<MediaRecording>;
  startFace(camera: MediaStreamTrack, options: FaceStartOptions): Promise<FaceHandle>;
  visionConfig(policy: ServicesStarted["policy"]): VisionConfig;
  /** Subscribes to a Rust event; resolves to the unsubscribe function. */
  listen(event: string, handler: (payload: unknown) => void): Promise<() => void>;
  /** Runs `run` after `ms`; returns the cancel function. */
  schedule(run: () => void, ms: number): () => void;
  /** One frame of the camera as a JPEG (an evidence picture the server asked for). */
  cameraFrame(camera: MediaStreamTrack): Promise<Uint8Array>;
  /** Hands Rust the frame for its snapshot request; Rust sends it. */
  sendSnapshot(requestId: string, jpeg: Uint8Array): Promise<unknown>;
  /** Writes why a part failed to the app's log (C8-15): the run of 2026-12-02 never said. */
  logProblem(part: ServicePart, reason: string): Promise<unknown>;
}

export interface ServicesOptions {
  /** What the interview records, asked when the services start: a track that isn't on the list is
   * never recorded, not even for a moment. `null` (an older server) records everything. */
  records?: () => readonly Recorded[] | null;
  /** Retry delay for parts that failed to start. */
  retryMs?: number;
  maxRetries?: number;
  /** A part that couldn't start or has stopped, and why. */
  onProblem?: (part: ServicePart, reason: string) => void;
  /** A part that failed works again (the face module restarted or came back by itself). */
  onRecovered?: (part: ServicePart) => void;
  /** Every part started (a retry may have fixed what `onProblem` reported). */
  onReady?: () => void;
  /** The eye check taken before Start (C8-16): sent once as a proctoring event, and the
   * calibration the face module judges gaze against when it passed. */
  eyeCheck?: StoredEyeCheck | null;
  onEyeCheckSent?: () => void;
  /** Each frame the face module analysed (the look-away warning). */
  onObservation?: (observation: FaceObservation) => void;
  events: { trackRefused: string; stopMedia: string; snapshotRequest: string };
}

/** Browser time to the server's: `started_at` is in server time (`proctoring.md`). */
export function serverIso(offsetMs: number): (monotonicMs: number) => string {
  return (monotonicMs) => new Date(performance.timeOrigin + monotonicMs + offsetMs).toISOString();
}

/** A track's label while it captures; `null` once it has ended or is missing. */
export function liveLabel(track: MediaStreamTrack | null): string | null {
  return track && track.readyState === "live" ? track.label : null;
}

const WEBVIEW_TRACKS: readonly string[] = ["camera", "mic"];

/**
 * The webview's part of the interview services (SP-08b): it asks Rust to start them, then
 * feeds them. The face module's events go to Rust's proctoring queue, the camera and
 * microphone go to the recorder, and the devices in use are reported for the disconnect rules.
 * Ending it stops the face module first (its open episodes become events), waits for those
 * events to reach Rust, then stops the recording, then tells Rust to stop.
 */
export class InterviewServices {
  private tracks: LocalTracks | null = null;
  private recording: MediaRecording | null = null;
  private face: FaceHandle | null = null;
  private readonly pending = new Set<Promise<unknown>>();
  private readonly unlisten: (() => void)[] = [];
  private cancelRetry: (() => void) | null = null;
  private cancelFaceRestart: (() => void) | null = null;
  private attempts = 0;
  private faceAttempts = 0;
  private started: ServicesStarted | null = null;
  private eyeCheckSent = false;
  private failed = false;
  private reported = false;
  private disposed = false;
  private listening = false;
  private chain: Promise<unknown> = Promise.resolve();

  constructor(
    private readonly interviewId: string,
    private readonly deps: ServicesDeps,
    private readonly options: ServicesOptions,
  ) {}

  /**
   * Starts the services and the webview's part once `getTracks` has the media (called when
   * needed). Safe to call again: it only fills in what is missing.
   */
  start(getTracks: () => Promise<LocalTracks>): Promise<void> {
    return this.enqueueTask(() => this.ensure(getTracks));
  }

  /** The interview is over: ends everything, last events and segments first. Never rejects. */
  async stop(): Promise<void> {
    this.disposed = true;
    this.cancelPendingRetry();
    await this.enqueueTask(async () => {
      await this.stopWebview();
      try {
        await this.deps.servicesStop();
      } catch {
        // The server notices the missing heartbeats and flags a telemetry gap by itself.
      }
      this.release();
    });
  }

  /** The screen went away without the interview ending: let go of the webview's part. */
  dispose(): void {
    this.disposed = true;
    this.cancelPendingRetry();
    void this.enqueueTask(async () => {
      await this.stopWebview();
      this.release();
    });
  }

  private enqueueTask(task: () => Promise<void>): Promise<void> {
    const next = this.chain.then(task);
    this.chain = next.catch(() => undefined);
    return next.catch(() => undefined);
  }

  private async ensure(getTracks: () => Promise<LocalTracks>): Promise<void> {
    if (this.disposed) return;
    this.failed = false;
    let started: ServicesStarted;
    try {
      started = await this.deps.servicesStart(this.interviewId, this.records());
    } catch (error) {
      this.problem("proctoring", `the services couldn't be started: ${describe(error)}`);
      this.retryLater(getTracks);
      return;
    }
    if (this.disposed) return;
    this.started = started;
    await this.listen();
    if (started.recording || started.proctoring) {
      try {
        this.tracks ??= await getTracks();
      } catch (error) {
        this.problem("recording", `the camera and microphone didn't open: ${describe(error)}`);
      }
    }
    const tracks = this.tracks;
    if (tracks) {
      if (started.recording && !this.recording) await this.startRecording(tracks);
      if (started.proctoring && !this.face && tracks.camera) {
        if (await this.startFace(tracks.camera, started)) await this.sendEyeCheck();
      }
      if (started.proctoring) this.reportDevices(tracks);
    }
    for (const failed of started.problems) this.problem(failed.part, failed.code);
    if (this.failed) {
      this.retryLater(getTracks);
    } else {
      this.options.onReady?.();
    }
  }

  private records(): readonly Recorded[] | null {
    return this.options.records?.() ?? null;
  }

  private problem(part: ServicePart, reason: string): void {
    this.failed = true;
    void this.deps.logProblem(part, reason).catch(() => undefined);
    this.options.onProblem?.(part, reason);
  }

  private async startRecording(tracks: LocalTracks): Promise<void> {
    const records = this.records();
    const wanted = [
      records === null || records.includes("camera") ? tracks.camera : null,
      records === null || records.includes("mic") ? tracks.mic : null,
    ];
    const live = wanted.filter(
      (track): track is MediaStreamTrack => track !== null && track.readyState === "live",
    );
    if (live.length === 0) return;
    try {
      this.recording = await this.deps.startRecording(new MediaStream(live), {
        onError: (track, message) => this.problem("recording", `${track}: ${message}`),
      });
    } catch (error) {
      this.problem("recording", `the recording didn't start: ${describe(error)}`);
    }
  }

  /** Starts the face module; false (and the problem reported) when it couldn't. */
  private async startFace(camera: MediaStreamTrack, started: ServicesStarted): Promise<boolean> {
    try {
      const offset = await this.deps.clockOffsetMs();
      this.face = await this.deps.startFace(camera, {
        config: this.deps.visionConfig(started.policy),
        toServerIso: serverIso(offset),
        onEvent: (event) => this.forward(event),
        onError: (message) => this.faceFailed(message),
        onRecovered: () => this.faceRecovered(),
        calibration: calibrationOf(this.options.eyeCheck ?? null),
        trackGaze: true,
        ...(this.options.onObservation ? { onObservation: this.options.onObservation } : {}),
      });
      return true;
    } catch (error) {
      this.problem("vision", `the face module didn't start: ${describe(error)}`);
      return false;
    }
  }

  /** The eye check goes to the proctoring queue once, when the interview's session is open. */
  private async sendEyeCheck(): Promise<void> {
    const check = this.options.eyeCheck;
    if (!check || check.sent || this.eyeCheckSent) return;
    this.eyeCheckSent = true;
    try {
      const now = serverIso(await this.deps.clockOffsetMs())(performance.now());
      await this.deps.enqueue(eyeCheckEvent(check, now));
      this.options.onEyeCheckSent?.();
    } catch {
      this.eyeCheckSent = false;
    }
  }

  /** Mid-interview, only the face module restarts (C8-15); the rest keeps running. */
  private faceFailed(reason: string): void {
    this.problem("vision", reason);
    this.scheduleFaceRestart();
  }

  private faceRecovered(): void {
    this.cancelFaceRestart?.();
    this.cancelFaceRestart = null;
    this.faceAttempts = 0;
    this.options.onRecovered?.("vision");
  }

  private scheduleFaceRestart(): void {
    const max = this.options.maxRetries ?? 5;
    if (this.disposed || this.cancelFaceRestart || this.faceAttempts >= max) return;
    this.faceAttempts += 1;
    this.cancelFaceRestart = this.deps.schedule(() => {
      this.cancelFaceRestart = null;
      void this.enqueueTask(() => this.restartFace());
    }, this.options.retryMs ?? 10_000);
  }

  private async restartFace(): Promise<void> {
    const camera = this.tracks?.camera;
    const started = this.started;
    if (this.disposed || !camera || !started) return;
    const old = this.face;
    this.face = null;
    old?.stop();
    if (await this.startFace(camera, started)) {
      this.faceAttempts = 0;
      this.options.onRecovered?.("vision");
    } else {
      this.scheduleFaceRestart();
    }
  }

  /** Face events go to Rust's queue; stopping waits for the ones still on their way. */
  private forward(event: CameraEvent): void {
    const sent = this.deps.enqueue(event).catch(() => undefined);
    this.pending.add(sent);
    void sent.finally(() => this.pending.delete(sent));
  }

  private reportDevices(tracks: LocalTracks): void {
    if (this.reported) return;
    this.reported = true;
    const report = () => {
      void this.deps
        .setDevices(liveLabel(tracks.camera), liveLabel(tracks.mic))
        .catch(() => undefined);
    };
    report();
    for (const track of [tracks.camera, tracks.mic]) {
      // An unplugged device ends its track; the disconnect rules need to know.
      track?.addEventListener("ended", report, { once: true });
    }
  }

  private async listen(): Promise<void> {
    if (this.listening) return;
    this.listening = true;
    try {
      this.unlisten.push(
        await this.deps.listen(this.options.events.trackRefused, (track) => {
          if (typeof track === "string" && WEBVIEW_TRACKS.includes(track)) {
            void this.recording?.stopTrack(track as WebviewTrack).catch(() => undefined);
          }
        }),
        await this.deps.listen(this.options.events.stopMedia, () => {
          void this.enqueueTask(() => this.stopWebview());
        }),
        await this.deps.listen(this.options.events.snapshotRequest, (payload) => {
          void this.answerSnapshot(payload);
        }),
      );
    } catch {
      // Without the events the interview still works; Rust refuses late segments.
    }
  }

  /** Rust's snapshot request (proctoring.md, `snapshot_requests`): one frame of the
   * interview's own camera, for that request only. Rust uploads it; if no frame comes, Rust's
   * wait ends and the interview goes on. */
  private async answerSnapshot(payload: unknown): Promise<void> {
    const requestId =
      typeof payload === "object" && payload !== null
        ? (payload as { request_id?: unknown }).request_id
        : undefined;
    const camera = this.tracks?.camera;
    if (typeof requestId !== "string" || !camera || camera.readyState !== "live") return;
    try {
      await this.deps.sendSnapshot(requestId, await this.deps.cameraFrame(camera));
    } catch {
      // Rust's wait for the frame ends on its own.
    }
  }

  private retryLater(getTracks: () => Promise<LocalTracks>): void {
    if (this.disposed) return;
    // Never given up: an outage at the start can last minutes, and the rest of the interview
    // must still be recorded and monitored. After a few tries it waits longer.
    const quick = this.options.maxRetries ?? 5;
    const wait = (this.options.retryMs ?? 10_000) * (this.attempts < quick ? 1 : 3);
    this.attempts += 1;
    this.cancelRetry = this.deps.schedule(() => {
      this.cancelRetry = null;
      void this.start(getTracks);
    }, wait);
  }

  private cancelPendingRetry(): void {
    this.cancelRetry?.();
    this.cancelRetry = null;
    this.cancelFaceRestart?.();
    this.cancelFaceRestart = null;
  }

  private async stopWebview(): Promise<void> {
    const face = this.face;
    this.face = null;
    face?.stop();
    await Promise.allSettled([...this.pending]);
    const recording = this.recording;
    this.recording = null;
    try {
      await recording?.stop();
    } catch (error) {
      this.problem("recording", `the recording didn't stop cleanly: ${describe(error)}`);
    }
  }

  private release(): void {
    for (const stop of this.unlisten.splice(0)) stop();
    const tracks = this.tracks;
    this.tracks = null;
    if (tracks?.owned) {
      for (const track of [tracks.camera, tracks.mic]) track?.stop();
    }
  }
}

/** An error's message for the log, never its stack. */
function describe(error: unknown): string {
  if (error instanceof Error) return error.message;
  if (typeof error === "object" && error !== null && "code" in error) {
    return String((error as { code: unknown }).code);
  }
  return String(error);
}
