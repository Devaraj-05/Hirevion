/**
 * The interview report's plain-language judgements (C8-19, owner 2026-12-04: "clear and user
 * friendly reports"), kept apart from the components. None of them is a hiring decision: that
 * stays with the people hiring (PRD §6).
 */

export type ScoreBand = "strong" | "good" | "mixed" | "weak";

/** The overall AI score in words, out of 10. */
export function scoreBand(score: number | null | undefined): ScoreBand | null {
  if (score === null || score === undefined) return null;
  if (score >= 8) return "strong";
  if (score >= 6) return "good";
  if (score >= 4) return "mixed";
  return "weak";
}

export type IntegrityLevel = "clean" | "concerns" | "serious";

/** From the counts by severity (events a reviewer dismissed are already left out). */
export function integrityLevel(
  counts: Partial<Record<string, number>> | null | undefined,
): IntegrityLevel | null {
  if (!counts) return null;
  if ((counts.CRITICAL ?? 0) > 0) return "serious";
  if ((counts.WARNING ?? 0) > 0) return "concerns";
  return "clean";
}
