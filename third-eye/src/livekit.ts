import {
  LocalVideoTrack,
  Room,
  RoomEvent,
  Track,
  TrackEvent,
  type TrackPublishOptions,
  VideoPresets,
} from "livekit-client";
import {
  actualFacing,
  cameraConstraints,
  captureOptions,
  type Facing,
  sending,
  watchMuted,
} from "./camera";
import type { CameraTrack, Credentials, EyeDeps, RoomLike } from "./session";

/** The browser's side of `EyeDeps`: the phone's camera at 720p/15 fps, LiveKit, Wake Lock. */

export class LiveCamera implements CameraTrack {
  private lost: () => void = () => undefined;
  private unwatch: () => void = () => undefined;

  private constructor(
    readonly track: LocalVideoTrack,
    private asked: Facing,
  ) {
    // The phone ended the camera (iOS does for a call); `stop` doesn't raise this.
    track.on(TrackEvent.Ended, () => this.lost());
    this.watch();
  }

  static async open(facing: Facing): Promise<LiveCamera> {
    const stream = await navigator.mediaDevices.getUserMedia(cameraConstraints(facing));
    const captured = stream.getVideoTracks()[0];
    if (!captured) {
      throw new DOMException("The camera returned no video", "NotFoundError");
    }
    try {
      await sending(captured);
    } catch (error) {
      captured.stop();
      throw error;
    }
    return new LiveCamera(new LocalVideoTrack(captured), facing);
  }

  /** The camera that really films. */
  get facing(): Facing {
    return actualFacing(this.asked, this.track.mediaStreamTrack.getSettings());
  }

  onLost(handler: () => void): void {
    this.lost = handler;
  }

  /** Films with `facing` (or restarts the same camera): the published track stays the same. */
  async film(facing: Facing): Promise<void> {
    this.unwatch();
    await this.track.restartTrack(captureOptions(facing));
    this.asked = facing;
    this.watch();
  }

  stop(): void {
    this.unwatch();
    this.track.stop();
  }

  private watch() {
    this.unwatch = watchMuted(this.track.mediaStreamTrack, () => this.lost());
  }
}

/**
 * How the phone sends its camera: 720p at 1.2 Mbps for the recorder and the vision agent, plus a
 * 180p simulcast layer the candidate's laptop shows in its side camera tile (C8-12).
 */
export const CAMERA_PUBLISH: TrackPublishOptions = {
  source: Track.Source.Camera,
  simulcast: true,
  videoSimulcastLayers: [VideoPresets.h180],
  videoEncoding: { maxBitrate: 1_200_000, maxFramerate: 15 },
};

class LiveRoom implements RoomLike {
  constructor(readonly room: Room) {}

  get connected(): boolean {
    return this.room.state === "connected";
  }

  async publishCamera(camera: CameraTrack): Promise<void> {
    await this.room.localParticipant.publishTrack((camera as LiveCamera).track, CAMERA_PUBLISH);
  }

  async unpublishCamera(): Promise<void> {
    for (const publication of this.room.localParticipant.videoTrackPublications.values()) {
      if (publication.track) {
        await this.room.localParticipant.unpublishTrack(publication.track, true);
      }
    }
  }

  async disconnect(): Promise<void> {
    await this.room.disconnect();
  }

  onDisconnected(handler: () => void): void {
    this.room.on(RoomEvent.Disconnected, handler);
  }

  onLink(handler: (up: boolean) => void): void {
    this.room.on(RoomEvent.SignalReconnecting, () => handler(false));
    this.room.on(RoomEvent.Reconnecting, () => handler(false));
    this.room.on(RoomEvent.Reconnected, () => handler(true));
  }
}

let wakeLock: WakeLockSentinel | null = null;

export interface BrowserHooks {
  rejoin(): Promise<Credentials>;
  /** Which camera the candidate wants; asked each time one is opened. */
  facing(): Facing;
  onCamera(camera: LiveCamera): void;
  /** Whether the page keeps the screen on; false where the browser can't or won't. */
  onScreen(held: boolean): void;
}

export function browserDeps(hooks: BrowserHooks): EyeDeps {
  return {
    openCamera: async () => {
      const camera = await LiveCamera.open(hooks.facing());
      hooks.onCamera(camera);
      return camera;
    },
    connect: async (url, token) => {
      const room = new Room({ adaptiveStream: false, dynacast: false });
      await room.connect(url, token, { autoSubscribe: false });
      return new LiveRoom(room);
    },
    rejoin: hooks.rejoin,
    holdWakeLock: async () => {
      // Safari 16.4+ and Chrome: keeps the screen on while the camera runs. The browser lets
      // it go when the page is hidden, so it is asked for again each time the camera is live.
      if (!wakeLock && "wakeLock" in navigator) {
        const held = await navigator.wakeLock.request("screen").catch(() => null);
        wakeLock = held;
        held?.addEventListener("release", () => {
          if (wakeLock === held) wakeLock = null;
        });
      }
      hooks.onScreen(wakeLock !== null);
    },
    releaseWakeLock: async () => {
      const held = wakeLock;
      wakeLock = null;
      await held?.release().catch(() => undefined);
    },
    wait: (ms) => new Promise((resolve) => window.setTimeout(resolve, ms)),
  };
}
