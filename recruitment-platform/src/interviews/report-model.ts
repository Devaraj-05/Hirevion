import { DIMENSIONS, type Dimension } from "./evaluation-model";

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

export interface CriterionAverage {
  criterion: Dimension;
  average: number;
  /** The questions it is averaged over. */
  count: number;
}

/** Each evaluation criterion's average over the questions scored on it, in the rubric's order. */
export function criteriaAverages(
  questions: readonly { scores?: Partial<Record<string, number>> | null }[],
): CriterionAverage[] {
  const averages: CriterionAverage[] = [];
  for (const criterion of DIMENSIONS) {
    const values = questions
      .map((question) => question.scores?.[criterion])
      .filter((value): value is number => typeof value === "number");
    if (values.length === 0) continue;
    const sum = values.reduce((total, value) => total + value, 0);
    averages.push({ criterion, average: sum / values.length, count: values.length });
  }
  return averages;
}

interface RankedEvent {
  id: string;
  event: string;
  severity: string;
  offset_ms?: number | null;
}

const RANK: Record<string, number> = { CRITICAL: 0, WARNING: 1 };

/** One kind of event in the summary: its most serious, earliest occurrence and how many there were. */
export interface TopEvent<T> {
  event: T;
  count: number;
}

/** The kinds of event that matter most: the most serious first, then the earliest, each named once
 * with its count; information and the app list left out. */
export function topEvents<T extends RankedEvent>(
  events: readonly T[],
  count: number,
): TopEvent<T>[] {
  const ranked = events
    .filter((item) => item.severity in RANK && item.event !== "PROCESS_INVENTORY")
    .sort(
      (a, b) =>
        (RANK[a.severity] ?? 2) - (RANK[b.severity] ?? 2) ||
        (a.offset_ms ?? Number.POSITIVE_INFINITY) - (b.offset_ms ?? Number.POSITIVE_INFINITY),
    );
  const kinds = new Map<string, TopEvent<T>>();
  for (const item of ranked) {
    const known = kinds.get(item.event);
    if (known) known.count += 1;
    else kinds.set(item.event, { event: item, count: 1 });
  }
  return [...kinds.values()].slice(0, count);
}

export interface PictureFilter {
  /** `all`, or one event name. */
  kind: string;
  /** `all`, `CRITICAL` or `WARNING`. */
  severity: string;
}

/** Whether a picture's event passes the filter; a picture without an event passes "all" only. */
export function pictureMatches(
  event: { event: string; severity: string } | undefined,
  filter: PictureFilter,
): boolean {
  if (!event) return filter.kind === "all" && filter.severity === "all";
  return (
    (filter.kind === "all" || filter.kind === event.event) &&
    (filter.severity === "all" || filter.severity === event.severity)
  );
}
