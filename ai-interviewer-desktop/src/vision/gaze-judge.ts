import { type Calibration, calibratedDirection, judge, ScreenFit } from "./calibration";
import type { GazeDirection, GazeReading } from "./gaze";
import type { FrameStats } from "./types";

/** A gaze direction older than this is stale (the landmarker didn't run): no claim. */
const GAZE_FRESH_MS = 500;
/** Below this mean brightness (0 to 1) the eyes can't be read: not measured, in the eye check and
 * in the interview alike. An obstructed picture is darker still (0.06). */
export const GAZE_MIN_LUMA = 0.15;

/** A frame's reading, unless the picture is too dark for the eyes to be read. */
export function clearReading(
  reading: GazeReading | null | undefined,
  frame: FrameStats | null,
): GazeReading | null {
  if (!reading || (frame !== null && frame.meanLuma < GAZE_MIN_LUMA)) return null;
  return reading;
}

/**
 * Turns readings into a direction, or into null: not measured. Null whenever a claim couldn't be
 * defended (C9, ADR-0112): no eye check, one that didn't pass or is too rough, an agreed
 * accommodation, eyes that can't be read, several faces, or an eye check that no longer fits how
 * the candidate sits. The interview and the measuring tool (`eval/gaze-eval.ts`) use this same
 * class.
 */
export class GazeJudge {
  private readonly calibration: Calibration | null;
  private readonly fit = new ScreenFit();
  private latest: { direction: GazeDirection; at: number } | null = null;

  /** `measured` is false when the session agreed not to judge where the candidate looks. */
  constructor(calibration: Calibration | null | undefined, measured: boolean) {
    const usable =
      measured &&
      calibration != null &&
      judge(calibration.corners, calibration.centre).verdict === "passed";
    this.calibration = usable ? calibration : null;
  }

  /** Whether anything can be claimed at all in this interview. */
  get measuring(): boolean {
    return this.calibration !== null;
  }

  /** Whether the eye check describes how the candidate sits now, at the latest reading. */
  get fitting(): boolean {
    return this.fit.now;
  }

  /** A frame at `t` (monotonic ms) with the faces in it and its reading, null when the eyes
   * weren't read. The direction, or the latest one while it's fresh. */
  look(t: number, reading: GazeReading | null, faces: number): GazeDirection | null {
    if (!this.calibration) return null;
    if (reading && faces === 1) {
      const away = this.latest !== null && this.latest.direction !== "center";
      this.latest = this.fit.fits(t, reading, this.calibration)
        ? { direction: calibratedDirection(reading, this.calibration, away), at: t }
        : null;
    }
    if (!this.latest || t - this.latest.at > GAZE_FRESH_MS) return null;
    return this.latest.direction;
  }
}
