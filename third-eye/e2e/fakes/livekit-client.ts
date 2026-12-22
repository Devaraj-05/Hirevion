/**
 * Stands in for `livekit-client` in the page tests (`vite --mode e2e`, never in a real build):
 * Playwright's WebKit has no WebRTC, so on the iPhone's engine only the page itself can be
 * tested: what it asks the phone for, when it lets the camera go, and what it tells the room.
 * The room's side is `service.ts`, reached over `/e2e/room`. Real media is `streaming.spec.ts`
 * (Chromium and Firefox) and a real iPhone (`docs/acceptance/third-eye-phones.md`).
 */

export const RoomEvent = {
  Disconnected: "disconnected",
  SignalReconnecting: "signalReconnecting",
  Reconnecting: "reconnecting",
  Reconnected: "reconnected",
} as const;
export const TrackEvent = { Ended: "ended" } as const;
export const Track = { Source: { Camera: "camera" } } as const;
export const VideoPresets = { h180: {} } as const;
export type TrackPublishOptions = Record<string, unknown>;

type Handler = () => void;

class Emitter {
  private readonly handlers = new Map<string, Set<Handler>>();
  on(event: string, handler: Handler): this {
    const all = this.handlers.get(event) ?? new Set();
    this.handlers.set(event, all.add(handler));
    return this;
  }
  emit(event: string): void {
    for (const handler of this.handlers.get(event) ?? []) handler();
  }
}

export class LocalVideoTrack extends Emitter {
  constructor(public mediaStreamTrack: MediaStreamTrack) {
    super();
    this.watch();
  }
  private readonly ended = () => this.emit(TrackEvent.Ended);
  private watch() {
    this.mediaStreamTrack.addEventListener("ended", this.ended);
  }
  attach(video: HTMLVideoElement): void {
    if (typeof MediaStream === "function" && this.mediaStreamTrack instanceof EventTarget) {
      try {
        video.srcObject = new MediaStream([this.mediaStreamTrack]);
      } catch {
        // A stand-in track (no canvas capture in this engine): there is no picture to show.
      }
    }
  }
  /** As the real one: the camera is let go before the other lens is asked for. */
  async restartTrack(options: { facingMode?: string }): Promise<void> {
    this.mediaStreamTrack.removeEventListener("ended", this.ended);
    this.mediaStreamTrack.stop();
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: options.facingMode ?? "environment" },
    });
    this.mediaStreamTrack = stream.getVideoTracks()[0] as MediaStreamTrack;
    this.watch();
  }
  stop(): void {
    this.mediaStreamTrack.removeEventListener("ended", this.ended);
    this.mediaStreamTrack.stop();
  }
  async getRTCStatsReport(): Promise<undefined> {
    return undefined;
  }
}

async function tell(action: string, token: string): Promise<boolean> {
  try {
    const answer = await fetch("/e2e/room", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, token }),
    });
    return answer.ok;
  } catch {
    return false;
  }
}

export class Room extends Emitter {
  state: "disconnected" | "connected" = "disconnected";
  private token = "";
  readonly localParticipant = {
    videoTrackPublications: new Map<string, { track: LocalVideoTrack }>(),
    publishTrack: async (track: LocalVideoTrack): Promise<void> => {
      if (!(await tell("publish", this.token))) throw new Error("publishing failed");
      this.localParticipant.videoTrackPublications.set("camera", { track });
    },
    unpublishTrack: async (track: LocalVideoTrack, stop?: boolean): Promise<void> => {
      this.localParticipant.videoTrackPublications.clear();
      if (stop) track.stop();
      await tell("unpublish", this.token);
    },
  };

  async connect(_url: string, token: string): Promise<void> {
    if (!(await tell("join", token))) throw new Error("could not reach the room");
    this.token = token;
    this.state = "connected";
    (window as unknown as { room: Room }).room = this;
  }

  async disconnect(): Promise<void> {
    if (this.state === "disconnected") return;
    this.state = "disconnected";
    await tell("leave", this.token);
    this.emit(RoomEvent.Disconnected);
  }

  /** The test's: the server or the network ended the connection. */
  drop(): void {
    if (this.state === "disconnected") return;
    this.state = "disconnected";
    this.emit(RoomEvent.Disconnected);
  }
}
