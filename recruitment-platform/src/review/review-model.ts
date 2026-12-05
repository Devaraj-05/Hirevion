/**
 * The review workspace's plain logic (C8-21, owner 2026-12-04: "make it clean"): proctoring events
 * grouped by kind, so twelve "blocked application" events read as one line with its occurrences,
 * and which recording the player opens on.
 */

const RANK: Record<string, number> = { CRITICAL: 2, WARNING: 1, INFO: 0 };

export interface KindGroup<T extends { severity: string }> {
  kind: string;
  /** The worst severity among its events. */
  severity: T["severity"];
  events: T[];
}

/** Events by kind, in the order each kind first happened. */
export function groupByKind<T extends { event: string; severity: string }>(
  events: readonly T[],
): KindGroup<T>[] {
  const groups: KindGroup<T>[] = [];
  for (const item of events) {
    const group = groups.find((one) => one.kind === item.event);
    if (!group) {
      groups.push({ kind: item.event, severity: item.severity, events: [item] });
      continue;
    }
    group.events.push(item);
    if ((RANK[item.severity] ?? 0) > (RANK[group.severity] ?? 0)) group.severity = item.severity;
  }
  return groups;
}

/** The recording the player shows first: the first video that plays, else the first recording
 * that plays, else the first there is. */
export function trackChoice(
  tracks: readonly { track: string; kind: string; url?: string | null }[],
): string | null {
  const plays = tracks.filter((track) => track.url);
  return (
    plays.find((track) => track.kind !== "audio")?.track ??
    plays[0]?.track ??
    tracks[0]?.track ??
    null
  );
}
