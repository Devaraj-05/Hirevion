import { PairingError } from "./api";

/**
 * The phone's streaming loop, free of the browser and LiveKit so it can be tested:
 *
 * - **start:** open the camera, join the room, publish, keep the screen on (Wake Lock);
 * - **hidden** (the phone locked, or the candidate switched apps): unpublish at once, so the
 *   server's LiveKit webhook flags the third eye within seconds, and let the camera go;
 * - **visible:** publish again, rejoining with a fresh token if the room dropped meanwhile;
 * - **camera lost** (a phone call or another app took it): unpublish at once, for the same
 *   reason, then ask for the camera again until the phone gives it back;
 * - **dropped** while visible: reconnect by itself, backing off, for as long as the page is
 *   open. Only a pairing that is over ends it: the phone never asks for a new QR code because
 *   the Wi-Fi was away for long.
 */

export interface CameraTrack {
  stop(): void;
  /** `handler` runs when the phone takes the camera away (not when `stop` lets it go). */
  onLost?(handler: () => void): void;
}

export interface RoomLike {
  readonly connected: boolean;
  publishCamera(track: CameraTrack): Promise<void>;
  unpublishCamera(): Promise<void>;
  disconnect(): Promise<void>;
  onDisconnected(handler: () => void): void;
  /** The connection is shaky and LiveKit is mending it itself (`false`), or it is back. */
  onLink?(handler: (up: boolean) => void): void;
}

export interface Credentials {
  url: string;
  token: string;
}

export interface EyeDeps {
  openCamera(): Promise<CameraTrack>;
  connect(url: string, token: string): Promise<RoomLike>;
  /** A fresh token for this pairing (the device secret, `POST /third-eye/rejoin`). */
  rejoin(): Promise<Credentials>;
  holdWakeLock(): Promise<void>;
  releaseWakeLock(): Promise<void>;
  wait(ms: number): Promise<void>;
}

export type EyeState =
  | "idle"
  | "starting"
  | "live"
  | "paused"
  | "reconnecting"
  | "interrupted"
  | "blocked"
  | "failed"
  | "over"
  | "ended";

const BACKOFF_MS = [1_000, 2_000, 4_000, 8_000];
const LONGEST_WAIT_MS = 15_000;

/** How long to wait before try number `attempt` (from 0): quickly at first, then steadily. */
export const retryDelay = (attempt: number): number => BACKOFF_MS[attempt] ?? LONGEST_WAIT_MS;

const named = (error: unknown, ...names: string[]) =>
  error instanceof Error && names.includes(error.name);

/** The person, or the phone's settings, refused the camera. */
export const isRefusal = (error: unknown) => named(error, "NotAllowedError", "SecurityError");
/** Something else on the phone holds the camera; it can come back by itself. */
export const isBusy = (error: unknown) => named(error, "NotReadableError", "AbortError");

/** The camera opened, but the room couldn't be reached or didn't take it. */
class LinkError extends Error {
  constructor(cause: unknown) {
    super(cause instanceof Error ? cause.message : String(cause), { cause });
    this.name = "LinkError";
  }
}

export class EyeSession {
  private room: RoomLike | null = null;
  private camera: CameraTrack | null = null;
  private state: EyeState = "idle";
  private pending: Promise<void> = Promise.resolve();
  private stopping = false;
  /** False while the page is hidden; work that finishes then pauses again. */
  private foreground = true;
  /** This session is mending itself, so a room or a camera lost meanwhile starts nothing new. */
  private recovering = false;
  /** Ends the current backoff early (the network is back, or there's nothing left to wait for). */
  private wake: (() => void) | null = null;

  constructor(
    private readonly deps: EyeDeps,
    /** What the phone was given when it paired; null (or an old one) asks for a fresh one. */
    private readonly first: Credentials | null,
    private readonly onState: (state: EyeState) => void,
  ) {}

  get current(): EyeState {
    return this.state;
  }

  private set(state: EyeState) {
    if (state === this.state) return;
    this.state = state;
    this.onState(state);
  }

  /** Resolves once any reconnection in progress has finished. */
  settled(): Promise<void> {
    return this.pending;
  }

  /** Goes live, or keeps trying when the network or a busy camera is in the way. Throws only
   * what trying again can't fix (this phone has no camera the page can use). */
  async start(): Promise<void> {
    this.set("starting");
    try {
      await this.join(this.first ?? (await this.deps.rejoin()));
    } catch (error) {
      if (await this.over(error)) return;
      if (error instanceof LinkError || error instanceof PairingError) {
        this.recover("reconnecting");
      } else if (isRefusal(error)) {
        this.set("blocked");
      } else if (isBusy(error)) {
        this.recover("interrupted");
      } else {
        this.set("failed");
        throw error;
      }
      return;
    }
    if (!(await this.goLive())) this.recover("reconnecting");
  }

  async hidden(): Promise<void> {
    this.foreground = false;
    if (this.state === "live" || this.state === "reconnecting" || this.state === "interrupted") {
      await this.pause();
    }
  }

  private async pause(): Promise<void> {
    this.set("paused");
    this.wake?.();
    await this.withdraw();
    await this.deps.releaseWakeLock();
  }

  /** Takes the camera out of the room, so the server (and the interview computer) know now. */
  private async withdraw(): Promise<void> {
    const camera = this.camera;
    this.camera = null;
    const room = this.room;
    if (room?.connected) {
      await room.unpublishCamera().catch(() => undefined);
    }
    camera?.stop();
  }

  async visible(): Promise<void> {
    this.foreground = true;
    // `blocked`: the person may be back from the settings where they allowed the camera.
    if (this.state === "paused" || this.state === "blocked") await this.resume();
  }

  /** The person tapped "Try again" after allowing the camera. */
  async retry(): Promise<void> {
    if (this.state === "blocked") await this.resume();
  }

  /** The network came back: don't sit out the wait. */
  online(): void {
    this.wake?.();
  }

  private async resume(): Promise<void> {
    this.set("reconnecting");
    // A try begun before the lock ends first: two at once would throw each other out.
    this.pending = this.pending.then(() => this.resumeNow());
    await this.pending;
  }

  private async resumeNow(): Promise<void> {
    if (this.state !== "reconnecting") return;
    this.recovering = true;
    try {
      if ((await this.attempt()) || this.state !== "reconnecting") return;
    } finally {
      this.recovering = false;
    }
    await this.retryUntilLive("reconnecting");
  }

  /** The phone took the camera away (a call, another app), or it couldn't be switched. */
  cameraLost(): void {
    if (this.stopping || !this.camera) return;
    if (this.state === "live") {
      this.set("interrupted");
      this.pending = this.withdraw().then(() => this.retryUntilLive("interrupted"));
      return;
    }
    // Not live yet, or LiveKit is mending the connection: whoever finishes sees it is gone.
    this.camera.stop();
    this.camera = null;
  }

  /** Live, unless the page was hidden meanwhile: then the camera goes again at once. False
   * when the room or the camera was lost before the session got there. */
  private async goLive(): Promise<boolean> {
    if (!this.foreground) {
      await this.pause();
      return true;
    }
    await this.deps.holdWakeLock();
    if (this.stopping || this.state === "paused") return true;
    if (!this.room?.connected || !this.camera) return false;
    this.set("live");
    return true;
  }

  async stop(): Promise<void> {
    this.stopping = true;
    this.wake?.();
    this.camera?.stop();
    this.camera = null;
    await this.room?.disconnect();
    await this.deps.releaseWakeLock();
    this.set("ended");
  }

  private async openCamera(): Promise<CameraTrack> {
    const camera = await this.deps.openCamera();
    this.camera = camera;
    camera.onLost?.(() => {
      if (this.camera === camera) this.cameraLost();
    });
    return camera;
  }

  private async publish(room: RoomLike): Promise<void> {
    const camera = await this.openCamera();
    try {
      await room.publishCamera(camera);
    } catch (error) {
      this.release(camera);
      throw new LinkError(error);
    }
  }

  private async join(credentials: Credentials): Promise<void> {
    // An older room still mending its connection would come back and throw this one out.
    const left = this.room;
    this.room = null;
    await left?.disconnect().catch(() => undefined);
    const camera = await this.openCamera();
    try {
      const room = await this.deps.connect(credentials.url, credentials.token);
      this.room = room;
      room.onDisconnected(() => this.dropped(room));
      room.onLink?.((up) => this.link(room, up));
      await room.publishCamera(camera);
    } catch (error) {
      // A failed attempt mustn't keep the camera (its light, the battery, iOS's one capture).
      this.release(camera);
      throw new LinkError(error);
    }
  }

  private release(camera: CameraTrack) {
    camera.stop();
    if (this.camera === camera) this.camera = null;
  }

  /** LiveKit noticed a shaky connection and is mending it itself, or has. */
  private link(room: RoomLike, up: boolean) {
    if (room !== this.room || this.stopping || this.recovering) return;
    if (up && this.state === "paused") {
      // Locked while the connection was down: the goodbye couldn't be said then.
      void room.unpublishCamera().catch(() => undefined);
    } else if (!up) {
      if (this.state === "live") this.set("reconnecting");
    } else if (this.state === "reconnecting") {
      if (this.camera) this.set("live");
      else this.recover("interrupted");
    }
  }

  private dropped(room: RoomLike) {
    // A room this session replaced, its own goodbye, or a lock (`visible` rejoins): nothing to do.
    if (room !== this.room || this.stopping || this.recovering) return;
    if (this.state !== "live" && this.state !== "reconnecting") return;
    this.camera?.stop();
    this.camera = null;
    this.recover("reconnecting");
  }

  private recover(state: "reconnecting" | "interrupted") {
    this.set(state);
    this.pending = this.retryUntilLive(state);
  }

  /** Tries again and again while the session stays in `during`, waiting longer each time. */
  private async retryUntilLive(during: EyeState): Promise<void> {
    this.recovering = true;
    try {
      for (let attempt = 0; ; attempt += 1) {
        await this.backOff(retryDelay(attempt));
        if (this.stopping || this.state !== during) return;
        if ((await this.attempt()) || this.state !== during) return;
      }
    } finally {
      this.recovering = false;
    }
  }

  private async backOff(ms: number): Promise<void> {
    const woken = new Promise<void>((resolve) => {
      this.wake = resolve;
    });
    await Promise.race([this.deps.wait(ms), woken]);
    this.wake = null;
  }

  /** Whether `error` says trying again can't help: the interview or this pairing is over. */
  private async over(error: unknown): Promise<boolean> {
    if (!(error instanceof PairingError && error.final)) return false;
    this.set(error.code === "interview-over" ? "over" : "ended");
    await this.deps.releaseWakeLock();
    return true;
  }

  /** One try at being live again; true when there is nothing more to try. */
  private async attempt(): Promise<boolean> {
    try {
      if (this.room?.connected) {
        await this.withdraw(); // whatever a failed try left in the room
        await this.publish(this.room);
      } else {
        await this.join(await this.deps.rejoin());
      }
    } catch (error) {
      if (await this.over(error)) return true;
      if (isRefusal(error) && this.foreground) {
        this.set("blocked");
        return true;
      }
      return false;
    }
    return this.goLive();
  }
}
