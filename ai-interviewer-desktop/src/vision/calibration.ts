import type { GazeDirection, GazeReading } from "./gaze";

/**
 * The eye check before Start (C8-16, owner 2026-12-02): the candidate clicks 1 at the top-left,
 * 2 top-right, 3 bottom-right, 4 bottom-left and 5 at the centre. Each click's reading is where
 * they look at that spot. The four corners span their screen; the centre must sit in the middle
 * of that span, judged once, never retried. A passed check then defines "looking at the screen"
 * for the interview. Without one nothing is claimed about where the candidate looks: a check that
 * was skipped, unclear or too rough to trust means "not measured", never "looked away" (C9,
 * ADR-0112). The server judges the same numbers again (`proctoring/gaze.py`); the cases both must
 * agree on are in `docs/api/contracts/gaze-calibration-cases.json`.
 */
/** One point's reading: the median around its click, and how good that median is. */
export interface PointReading extends GazeReading {
  /** How many readings it was taken from. */
  samples?: number;
  /** How far the readings sat from their median, on the scale of `across` (0 is still). */
  spread?: number;
}

export interface Targets {
  topLeft: PointReading;
  topRight: PointReading;
  bottomRight: PointReading;
  bottomLeft: PointReading;
}

export interface Calibration {
  corners: Targets;
  centre: PointReading;
}

export type Verdict =
  | { verdict: "passed" }
  | { verdict: "failed"; reason: "not_centred" | "corners_too_close" | "unclear" };

/** Head turn and eye look on one scale: each term is 1 at the default "looking away" bound. */
const across = (r: GazeReading) => r.yaw / 0.12 + r.eyeX / 0.4;
const downwards = (r: GazeReading) => r.pitch / 0.1 + r.eyeY / 0.4;

/** The centre must sit inside the middle half of the corners' span, on both axes. */
const MIDDLE = [0.25, 0.75] as const;
/** Corners closer together than this weren't really looked at. */
const MIN_SPAN = 0.6;
/** A check below this quality is "unclear": the eye check's measurement (`eval/gaze-eval.ts`)
 * chose it, see ADR-0112. */
export const MIN_QUALITY = 0.5;
/** A point needs at least this many readings around its click. */
export const MIN_SAMPLES = 2;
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

const clamp = (value: number) => Math.min(1, Math.max(0, value));

/**
 * How well five points describe this candidate's screen, 0 to 1: the worst of
 *
 * - **size**: corners far enough apart for the eyes' noise not to matter;
 * - **shape**: opposite corners that agree (both left ones looked equally far left, ...);
 * - **middle**: the centre where the corners say it is;
 * - **stillness**: readings that held still at each point, against the screen's size, and
 *   enough of them. Points without those numbers (an older app) are judged on the rest here;
 *   the server takes them as not measured.
 */
export function quality(corners: Targets, centre: PointReading): number {
  const frame = frameOf(corners);
  const width = Math.abs(frame.left - frame.right);
  const height = Math.abs(frame.bottom - frame.top);
  const smallest = Math.min(width, height);
  if (smallest <= 0) return 0;
  const size = clamp((smallest - 0.4) / 0.8);
  const apart = Math.max(
    Math.abs(across(corners.topLeft) - across(corners.bottomLeft)) / width,
    Math.abs(across(corners.topRight) - across(corners.bottomRight)) / width,
    Math.abs(downwards(corners.topLeft) - downwards(corners.topRight)) / height,
    Math.abs(downwards(corners.bottomLeft) - downwards(corners.bottomRight)) / height,
  );
  const { u, w } = place(centre, frame);
  const off = Math.max(Math.abs(u - 0.5), Math.abs(w - 0.5));
  const points = [...Object.values(corners), centre] as PointReading[];
  if (points.some((point) => point.samples !== undefined && point.samples < MIN_SAMPLES)) return 0;
  const shake = Math.max(...points.map((point) => point.spread ?? 0)) / smallest;
  const worst = Math.min(
    size,
    clamp(1 - apart / 0.8),
    clamp(1 - off / 0.5),
    clamp(1 - shake / 0.3),
  );
  return Math.round(worst * 1000) / 1000;
}

export function judge(corners: Targets, centre: PointReading): Verdict {
  const frame = frameOf(corners);
  if (
    Math.abs(frame.left - frame.right) < MIN_SPAN ||
    Math.abs(frame.bottom - frame.top) < MIN_SPAN
  ) {
    return { verdict: "failed", reason: "corners_too_close" };
  }
  const { u, w } = place(centre, frame);
  const inside = (value: number) => value >= MIDDLE[0] && value <= MIDDLE[1];
  if (!inside(u) || !inside(w)) return { verdict: "failed", reason: "not_centred" };
  return quality(corners, centre) >= MIN_QUALITY
    ? { verdict: "passed" }
    : { verdict: "failed", reason: "unclear" };
}

/** Where on (or off) the screen a reading falls, against an eye check: `x` from the candidate's
 * right edge (0) to the left one (1), `y` from the top edge (0) to the bottom (1). */
export function onScreen(reading: GazeReading, calibration: Calibration): { x: number; y: number } {
  const { u, w } = place(reading, frameOf(calibration.corners));
  return { x: u, y: w };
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

/** Readings looked at to know whether the eye check still fits: the last minute's, one a second.
 * Longer would take longer to notice that somebody moved, and call it looking away meanwhile. */
const FIT_EVERY_MS = 1_000;
const FIT_READINGS = 60;
/** The screen must be looked at this many times before a look away from it means anything. */
export const SEEN_READINGS = 10;

/**
 * Whether the eye check still describes the candidate (C9): someone who moved their chair, or a
 * laptop whose lid was tilted, looks "away" while looking at the screen. Until the screen has been
 * looked at for a moment, and while most of the last minute falls outside it, the eye check
 * doesn't fit and nothing is claimed.
 */
export class ScreenFit {
  /** The latest answer of `fits`. */
  now = false;
  private seen = 0;
  private lastKept = Number.NEGATIVE_INFINITY;
  private readonly kept: { x: number; y: number }[] = [];

  /** Whether `reading` at `t` may be judged against `calibration`. */
  fits(t: number, reading: GazeReading, calibration: Calibration): boolean {
    this.now = this.judge(t, reading, calibration);
    return this.now;
  }

  private judge(t: number, reading: GazeReading, calibration: Calibration): boolean {
    const at = onScreen(reading, calibration);
    if (this.seen < SEEN_READINGS && inside(at)) this.seen += 1;
    if (t - this.lastKept >= FIT_EVERY_MS) {
      this.lastKept = t;
      this.kept.push(at);
      if (this.kept.length > FIT_READINGS) this.kept.shift();
    }
    if (this.seen < SEEN_READINGS) return false;
    if (this.kept.length < FIT_READINGS / 2) return true;
    return inside({ x: median(this.kept.map((k) => k.x)), y: median(this.kept.map((k) => k.y)) });
  }
}

const inside = (at: { x: number; y: number }) => at.x >= 0 && at.x <= 1 && at.y >= 0 && at.y <= 1;

/** How long before and after a click its reading is taken from. */
export const BEFORE_CLICK_MS = 200;
export const AFTER_CLICK_MS = 300;
/** The eyes have settled on the point by this long before the click: how still they held. */
const STILL_BEFORE_MS = 500;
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

  /** The median reading around a click at `t`, with how many readings it is from and how still
   * they were, or null when no clear face was seen. */
  median(t: number): PointReading | null {
    const from = (before: number) =>
      this.readings
        .filter((entry) => entry.t >= t - before && entry.t <= t + AFTER_CLICK_MS)
        .map((entry) => entry.reading);
    const near = from(BEFORE_CLICK_MS);
    if (near.length === 0) return null;
    const middle = {
      yaw: median(near.map((r) => r.yaw)),
      pitch: median(near.map((r) => r.pitch)),
      eyeX: median(near.map((r) => r.eyeX)),
      eyeY: median(near.map((r) => r.eyeY)),
    };
    const held = from(STILL_BEFORE_MS);
    const away = (axis: (r: GazeReading) => number) =>
      median(held.map((r) => Math.abs(axis(r) - axis(middle))));
    return {
      ...middle,
      samples: near.length,
      spread: Math.round(Math.max(away(across), away(downwards)) * 1000) / 1000,
    };
  }
}
