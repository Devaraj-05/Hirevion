/**
 * The interview's length in words (C8-7, ADR-0047), for the summary at a glance. The charts it
 * also served went with the old analytics panel (C8-27).
 */

/** Whole minutes and seconds of `ms` (rounded to the second). */
export function splitDuration(ms: number | null): { minutes: number; seconds: number } | null {
  if (ms === null) return null;
  const total = Math.round(ms / 1000);
  return { minutes: Math.floor(total / 60), seconds: total % 60 };
}
