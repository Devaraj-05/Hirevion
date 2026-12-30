/**
 * The three stills a person compares with the photo (ADR-0162): near the start, in the middle and
 * near the end of the interview. The last is taken again every few minutes after the middle, so an
 * interview that ends early has one too; the server keeps only the newest.
 */
export type Still = "start" | "middle" | "end";

const START_AFTER_S = 20;
const END_EVERY_S = 300;
/** The end's last picture, this long before the time runs out. */
const NEAR_END_S = 90;

export interface Taken {
  start?: number;
  middle?: number;
  end?: number;
}

/** The still due now; null when none is. Times are seconds of the interview's own clock. */
export function nextStill(elapsed: number, total: number, taken: Taken): Still | null {
  if (total <= 0) return null;
  if (taken.start === undefined && elapsed < total / 2) {
    return elapsed >= Math.min(START_AFTER_S, total / 4) ? "start" : null;
  }
  if (taken.middle === undefined) return elapsed >= total / 2 ? "middle" : null;
  if (taken.end === undefined) return elapsed >= taken.middle + 60 ? "end" : null;
  if (elapsed >= total - NEAR_END_S && taken.end < total - NEAR_END_S) return "end";
  return elapsed >= taken.end + END_EVERY_S ? "end" : null;
}

/** How long the whole interview is, from the server's own two times; 0 when it hasn't said. */
export function totalSeconds(startedAt?: string | null, deadlineAt?: string | null): number {
  if (!startedAt || !deadlineAt) return 0;
  const seconds = (Date.parse(deadlineAt) - Date.parse(startedAt)) / 1000;
  return Number.isFinite(seconds) && seconds > 0 ? seconds : 0;
}
