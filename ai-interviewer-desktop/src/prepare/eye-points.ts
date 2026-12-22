import type { EyeCheck } from "../interview/eye-check-store";
import { judge } from "../vision/calibration";
import type { GazeReading } from "../vision/gaze";

/**
 * The eye check's five points, one click each (C8-16), as a state machine that always ends
 * (C8-42, owner 2026-12-18): a click with no clear reading keeps the point once, and a second
 * miss on the same point leaves it unread and moves on, so glasses, dim light or a candidate who
 * can't hold a gaze is never stuck before Start. A check with an unread point fails as
 * `unclear`; like any failed check it's flagged for the recruiter, and the interview starts.
 */
export const POINT_COUNT = 5;

/** Misses on one point before it's left unread. */
export const MISSES_TO_MOVE_ON = 2;

export interface EyePoints {
  /** The point to click now, from 0. */
  index: number;
  /** Misses on this point so far. */
  misses: number;
  /** One entry per point done: its reading, or null when it couldn't be read. */
  taken: (GazeReading | null)[];
  /** What the last click did. */
  last: "taken" | "missed" | "moved-on" | null;
}

export function startPoints(): EyePoints {
  return { index: 0, misses: 0, taken: [], last: null };
}

export function isFinished(points: EyePoints): boolean {
  return points.taken.length >= POINT_COUNT;
}

export function afterClick(points: EyePoints, reading: GazeReading | null): EyePoints {
  if (isFinished(points)) return points;
  if (reading) {
    const taken = [...points.taken, reading];
    return { index: taken.length, misses: 0, taken, last: "taken" };
  }
  const misses = points.misses + 1;
  if (misses < MISSES_TO_MOVE_ON) return { ...points, misses, last: "missed" };
  const taken = [...points.taken, null];
  return { index: taken.length, misses: 0, taken, last: "moved-on" };
}

export type EyeOutcome = Omit<EyeCheck, "at">;

/** The verdict of five points done: judged when all five were read (C8-16), else unclear. */
export function outcome(points: EyePoints): EyeOutcome {
  const [topLeft, topRight, bottomRight, bottomLeft, centre] = points.taken;
  if (!topLeft || !topRight || !bottomRight || !bottomLeft || !centre) {
    return { verdict: "failed", reason: "unclear", corners: null, centre: null };
  }
  const corners = { topLeft, topRight, bottomRight, bottomLeft };
  return { ...judge(corners, centre), corners, centre };
}

/** The candidate skipped the check: flagged for the recruiter, and the interview starts. */
export function skippedOutcome(): EyeOutcome {
  return { verdict: "failed", reason: "skipped", corners: null, centre: null };
}
