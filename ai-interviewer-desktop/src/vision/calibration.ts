import type { GazeDirection, GazeReading } from "./gaze";

/**
 * The eye check before Start (C8-16, owner 2026-12-02): the candidate clicks 1 at the top-left,
 * 2 top-right, 3 bottom-right, 4 bottom-left and 5 at the centre. Each click's reading is where
 * they look at that spot. The four corners span their screen; the centre must sit in the middle
 * of that span, judged once, never retried. A passed check then defines "looking at the screen"
 * for the interview, in place of the first seconds' resting pose.
 */
export interface Targets {
  topLeft: GazeReading;
  topRight: GazeReading;
  bottomRight: GazeReading;
  bottomLeft: GazeReading;
}

export interface Calibration {
  corners: Targets;
  centre: GazeReading;
}

export type Verdict =
  | { verdict: "passed" }
  | { verdict: "failed"; reason: "not_centred" | "corners_too_close" };

/** Head turn and eye look on one scale: each term is 1 at the default "looking away" bound. */
const across = (r: GazeReading) => r.yaw / 0.12 + r.eyeX / 0.4;
const downwards = (r: GazeReading) => r.pitch / 0.1 + r.eyeY / 0.4;

/** The centre must sit inside the middle half of the corners' span, on both axes. */
const MIDDLE = [0.25, 0.75] as const;
/** Corners closer together than this weren't really looked at. */
const MIN_SPAN = 0.6;
/** How far past the screen's edge counts as away, and the narrower way back. */
const MARGIN = 0.25;
const MARGIN_BACK = 0.2;

interface Frame {
  /** The left corners' horizontal look, the right ones', the top ones' vertical, the bottom's. */
  left: number;
  right: number;
  top: number;
  bottom: number;
}

function frameOf(corners: Targets): Frame {
  const mean = (a: number, b: number) => (a + b) / 2;
  return {
    left: mean(across(corners.topLeft), across(corners.bottomLeft)),
    right: mean(across(corners.topRight), across(corners.bottomRight)),
    top: mean(downwards(corners.topLeft), downwards(corners.topRight)),
    bottom: mean(downwards(corners.bottomLeft), downwards(corners.bottomRight)),
  };
}

/** Where a reading falls on the screen: 0 at the right (top) corners, 1 at the left (bottom). */
function place(reading: GazeReading, frame: Frame): { u: number; w: number } {
  const width = frame.left - frame.right;
  const height = frame.bottom - frame.top;
  return {
    u: width === 0 ? 0.5 : (across(reading) - frame.right) / width,
    w: height === 0 ? 0.5 : (downwards(reading) - frame.top) / height,
  };
}

export function judge(corners: Targets, centre: GazeReading): Verdict {
  const frame = frameOf(corners);
  if (
    Math.abs(frame.left - frame.right) < MIN_SPAN ||
    Math.abs(frame.bottom - frame.top) < MIN_SPAN
  ) {
    return { verdict: "failed", reason: "corners_too_close" };
  }
  const { u, w } = place(centre, frame);
  const inside = (value: number) => value >= MIDDLE[0] && value <= MIDDLE[1];
  return inside(u) && inside(w)
    ? { verdict: "passed" }
    : { verdict: "failed", reason: "not_centred" };
}

/** Where the candidate looks, against a passed eye check: past an edge by more than the margin is
 * away, to that side, down or up (up since C8-20). */
export function calibratedDirection(
  reading: GazeReading,
  calibration: Calibration,
  wasAway: boolean,
): GazeDirection {
  const margin = wasAway ? MARGIN_BACK : MARGIN;
  const { u, w } = place(reading, frameOf(calibration.corners));
  if (u > 1 + margin) return "left";
  if (u < -margin) return "right";
  if (w > 1 + margin) return "down";
  if (w < -margin) return "up";
  return "center";
}

/** How long before and after a click its reading is taken from. */
export const BEFORE_CLICK_MS = 200;
export const AFTER_CLICK_MS = 300;
const KEEP_MS = 3_000;

const median = (values: number[]): number => {
  const sorted = [...values].sort((x, y) => x - y);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2
    ? (sorted[middle] ?? 0)
    : ((sorted[middle - 1] ?? 0) + (sorted[middle] ?? 0)) / 2;
};

/** The latest gaze readings, to take a click's reading from: one face in view, or nothing. */
export class ReadingWindow {
  private readonly readings: { t: number; reading: GazeReading }[] = [];

  add(t: number, reading: GazeReading | null, faces: number): void {
    if (reading && faces === 1) this.readings.push({ t, reading });
    while ((this.readings[0]?.t ?? t) < t - KEEP_MS) this.readings.shift();
  }

  /** The median reading around a click at `t`, or null when no clear face was seen. */
  median(t: number): GazeReading | null {
    const near = this.readings
      .filter((entry) => entry.t >= t - BEFORE_CLICK_MS && entry.t <= t + AFTER_CLICK_MS)
      .map((entry) => entry.reading);
    if (near.length === 0) return null;
    return {
      yaw: median(near.map((r) => r.yaw)),
      pitch: median(near.map((r) => r.pitch)),
      eyeX: median(near.map((r) => r.eyeX)),
      eyeY: median(near.map((r) => r.eyeY)),
    };
  }
}
