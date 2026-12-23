import type { PolicyView } from "@/admin/proctoring/api";

/** The proctoring policy as its form holds it: each event warns after some seconds or always has
 * one severity. Only what differs from the platform's defaults is saved as an override. */

type Tier = { warn_after_ms: number | null; critical_after_ms: number | null };
export type Overrides = Record<string, unknown> & {
  tiers?: Record<string, Tier>;
  fixed?: Record<string, string>;
  nudges?: Nudges;
};
export interface Nudges {
  enabled: boolean;
  min_severity: "WARNING" | "CRITICAL";
  cooldown_seconds: number;
  max_per_interview: number;
}
export type Row =
  | { mode: "tiers"; warn: string; critical: string }
  | { mode: "fixed"; severity: string };
export interface NudgeDraft {
  enabled: boolean;
  min_severity: Nudges["min_severity"];
  cooldown: string;
  most: string;
}

export const SEVERITIES = ["INFO", "WARNING", "CRITICAL"] as const;
const MAX_SECONDS = 3600;

const seconds = (ms: number | null | undefined) =>
  ms === null || ms === undefined ? "" : String(ms / 1000);
const milliseconds = (text: string) =>
  text.trim() === "" ? null : Math.round(Number(text) * 1000);

/** Empty (never), or a real number of seconds up to an hour. */
export const validSeconds = (text: string) =>
  text.trim() === "" ||
  (Number.isFinite(Number(text)) && Number(text) >= 0 && Number(text) <= MAX_SECONDS);

/** What is wrong with a row: a number that isn't one, or a warning after critical. */
export function rowProblem(row: Row): "seconds" | "order" | null {
  if (row.mode === "fixed") return null;
  if (!validSeconds(row.warn) || !validSeconds(row.critical)) return "seconds";
  const [warn, critical] = [milliseconds(row.warn), milliseconds(row.critical)];
  return warn !== null && critical !== null && warn > critical ? "order" : null;
}

const whole = (text: string, low: number, high: number) =>
  /^\d+$/.test(text.trim()) && Number(text) >= low && Number(text) <= high;
export const nudgeProblems = (draft: NudgeDraft) => ({
  cooldown: !whole(draft.cooldown, 10, 3600),
  most: !whole(draft.most, 0, 50),
});

export function rowsOf(view: PolicyView): Record<string, Row> {
  const overrides = (view.overrides ?? {}) as Overrides;
  const rows: Record<string, Row> = {};
  for (const event of view.defaults.events) {
    const fixed =
      overrides.fixed?.[event] ??
      (overrides.tiers?.[event] ? undefined : view.defaults.fixed[event]);
    const tier = overrides.tiers?.[event] ?? view.defaults.tiers[event];
    if (fixed) rows[event] = { mode: "fixed", severity: fixed };
    else if (tier) {
      rows[event] = {
        mode: "tiers",
        warn: seconds(tier.warn_after_ms),
        critical: seconds(tier.critical_after_ms),
      };
    }
  }
  return rows;
}

export function nudgesOf(view: PolicyView): NudgeDraft {
  const nudges = {
    ...(view.defaults.nudges as unknown as Nudges),
    ...((view.overrides as Overrides | undefined)?.nudges ?? {}),
  };
  return {
    enabled: nudges.enabled,
    min_severity: nudges.min_severity,
    cooldown: String(nudges.cooldown_seconds),
    most: String(nudges.max_per_interview),
  };
}

export function overridesOf(
  view: PolicyView,
  rows: Record<string, Row>,
  nudges: NudgeDraft,
): Overrides {
  const tiers: Record<string, Tier> = {};
  const fixed: Record<string, string> = {};
  for (const [event, row] of Object.entries(rows)) {
    if (row.mode === "fixed") {
      if (view.defaults.fixed[event] !== row.severity) fixed[event] = row.severity;
      continue;
    }
    const tier = {
      warn_after_ms: milliseconds(row.warn),
      critical_after_ms: milliseconds(row.critical),
    };
    const base = view.defaults.tiers[event];
    if (
      !base ||
      base.warn_after_ms !== tier.warn_after_ms ||
      base.critical_after_ms !== tier.critical_after_ms
    ) {
      tiers[event] = tier;
    }
  }
  const usual = view.defaults.nudges as unknown as Nudges;
  const chosen: Nudges = {
    enabled: nudges.enabled,
    min_severity: nudges.min_severity,
    cooldown_seconds: Number(nudges.cooldown),
    max_per_interview: Number(nudges.most),
  };
  const nudged = (Object.keys(chosen) as (keyof Nudges)[]).some(
    (key) => chosen[key] !== usual[key],
  );
  const rest = Object.fromEntries(
    Object.entries(view.overrides ?? {}).filter(
      ([key]) => key !== "tiers" && key !== "fixed" && key !== "nudges",
    ),
  );
  return {
    ...rest,
    ...(Object.keys(tiers).length ? { tiers } : {}),
    ...(Object.keys(fixed).length ? { fixed } : {}),
    ...(nudged ? { nudges: chosen } : {}),
  };
}
