import { judge } from "../vision/calibration";
import type { GazeReading } from "../vision/gaze";
import type { EyeCheck } from "./eye-check-store";

/**
 * The eye check's five points as the candidate clicks them (C8-16; ADR-0104, owner 2026-12-18:
 * the check must have an exit). A click without a clear reading keeps the point once; the second
 * miss accepts it, flagged, so dim light or glasses never hold the candidate back.
 */
export const MISSES_PER_POINT = 2;

export interface EyePoints {
  /** One entry per finished point: its reading, or null when it was accepted without one. */
  readonly taken: readonly (GazeReading | null)[];
  /** Misses at the point now shown. */
  readonly misses: number;
}

export const NO_POINTS: EyePoints = { taken: [], misses: 0 };

export function clicked(points: EyePoints, reading: GazeReading | null): EyePoints {
  if (!reading && points.misses + 1 < MISSES_PER_POINT) {
    return { ...points, misses: points.misses + 1 };
  }
  return { taken: [...points.taken, reading], misses: 0 };
}

/** The result of five finished points: judged only when every one has a reading. */
export function eyeResult(taken: EyePoints["taken"], at: string): EyeCheck {
  const [topLeft, topRight, bottomRight, bottomLeft, centre = null] = taken;
  const corners =
    topLeft && topRight && bottomRight && bottomLeft
      ? { topLeft, topRight, bottomRight, bottomLeft }
      : null;
  if (corners && centre) return { ...judge(corners, centre), corners, centre, at };
  const unclear = taken.flatMap((reading, index) => (reading ? [] : [index + 1]));
  return { verdict: "failed", reason: "unclear_points", unclear, corners, centre, at };
}

/** A check with nothing measured: it couldn't run here, or the candidate skipped it. */
export function withoutPoints(reason: "unavailable" | "skipped", at: string): EyeCheck {
  return { verdict: "failed", reason, corners: null, centre: null, at };
}
