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

/** What the server found by comparing what the interview app says with what it sees (ADR-0115). */
const FINDINGS = [
  "app_altered",
  "app_replaced",
  "app_unanswered",
  "events_withheld",
  "recording_repeats",
  "no_process_list",
  "display_not_recorded",
];

/**
 * What a list calls an event. A phone no camera was sure of is a possible phone (C9, ADR-0112): the
 * camera's own report says so at the top of its details, the phone camera's under `third_eye`. The
 * server's findings about the app are each called by what was found.
 */
export function kindOf(event: { event: string; details?: Record<string, unknown> }): string {
  const reason = event.details?.reason;
  if (typeof reason === "string" && FINDINGS.includes(reason)) return reason.toUpperCase();
  if (event.event === "CANDIDATE_LEFT_VIEW" && event.details?.never_seen === true) {
    return "CANDIDATE_NEVER_IN_VIEW";
  }
  if (event.event !== "PHONE_DETECTED") return event.event;
  const thirdEye = event.details?.third_eye as { sure?: unknown } | null | undefined;
  const sure = event.details?.sure ?? thirdEye?.sure;
  return sure === false ? "POSSIBLE_PHONE" : event.event;
}

/** Events by kind, the worst kinds first and equals in the order they first happened (C9-12). */
export function groupByKind<
  T extends { event: string; severity: string; details?: Record<string, unknown> },
>(events: readonly T[]): KindGroup<T>[] {
  const groups: KindGroup<T>[] = [];
  for (const item of events) {
    const kind = kindOf(item);
    const group = groups.find((one) => one.kind === kind);
    if (!group) {
      groups.push({ kind, severity: item.severity, events: [item] });
      continue;
    }
    group.events.push(item);
    if ((RANK[item.severity] ?? 0) > (RANK[group.severity] ?? 0)) group.severity = item.severity;
  }
  // The sort is stable, so kinds of one severity keep their order.
  return groups.sort((a, b) => (RANK[b.severity] ?? 0) - (RANK[a.severity] ?? 0));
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
