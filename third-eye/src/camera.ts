import type { VideoCaptureOptions } from "livekit-client";

/** Which of the phone's cameras films: the rear one (the default) or the front one. */
export type Facing = "environment" | "user";

/** The product owner's decision (2026-11-15): a button flips between the two cameras. */
export function nextFacing(facing: Facing): Facing {
  return facing === "environment" ? "user" : "environment";
}

/** What `LocalVideoTrack.restartTrack` needs to film with `facing` at 720p and 15 fps. The
 * published track stays the same, so the interview's recording keeps going. */
export function captureOptions(facing: Facing): VideoCaptureOptions {
  return { facingMode: facing, resolution: { width: 1280, height: 720, frameRate: 15 } };
}

/** What `getUserMedia` needs for the same picture, when the camera is opened anew: after a
 * lock or a call the phone films with the camera the candidate chose, not the first one. */
export function cameraConstraints(facing: Facing): MediaStreamConstraints {
  return {
    audio: false,
    video: {
      facingMode: { ideal: facing },
      width: { ideal: 1280 },
      height: { ideal: 720 },
      frameRate: { ideal: 15, max: 15 },
    },
  };
}

/** The camera that really films: some phones answer with the other one. A device that doesn't
 * say (a computer's webcam) counts as what was asked for. */
export function actualFacing(asked: Facing, settings: MediaTrackSettings): Facing {
  const facing = settings.facingMode;
  return facing === "environment" || facing === "user" ? facing : asked;
}

/** The phone films a tall picture (it stands upright): the candidate and their laptop can't both
 * fit, so it has to be turned sideways. `0×0` is no picture yet. */
export function needsTurning(width: number, height: number): boolean {
  return height > width;
}

/** The part of a camera's track this file watches (a `MediaStreamTrack`). */
export interface CapturedTrack {
  readonly muted: boolean;
  addEventListener(type: "mute" | "unmute", handler: () => void): void;
  removeEventListener(type: "mute" | "unmute", handler: () => void): void;
}

/** How long a camera may send nothing before it counts as taken away. A phone mutes a camera
 * for a moment when it turns or switches lens; a call keeps it muted. */
export const MUTED_MS = 2_000;

const busy = () => new DOMException("The camera sends no picture", "NotReadableError");

/** Resolves once the camera sends a picture; rejects as busy when it stays muted (a call). */
export function sending(track: CapturedTrack, within = MUTED_MS): Promise<void> {
  if (!track.muted) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const done = () => {
      clearTimeout(timer);
      track.removeEventListener("unmute", done);
      resolve();
    };
    const timer = setTimeout(() => {
      track.removeEventListener("unmute", done);
      reject(busy());
    }, within);
    track.addEventListener("unmute", done);
  });
}

/** Runs `lost` when the phone mutes the camera and doesn't give it back; answers how to stop
 * watching (before the camera is switched or let go). */
export function watchMuted(track: CapturedTrack, lost: () => void, after = MUTED_MS): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const muted = () => {
    clearTimeout(timer);
    timer = setTimeout(lost, after);
  };
  const unmuted = () => clearTimeout(timer);
  track.addEventListener("mute", muted);
  track.addEventListener("unmute", unmuted);
  return () => {
    clearTimeout(timer);
    track.removeEventListener("mute", muted);
    track.removeEventListener("unmute", unmuted);
  };
}
