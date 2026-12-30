import type { EvidenceItem, ProctorEvent } from "@/interviews/proctoring-api";
import { groupByKind } from "@/review/review-model";

/**
 * What the Proctoring tab lists (C9-12, ADR-0172): the interview's events, the worst kinds first,
 * each moment with the pictures taken at it. Pure, so the rules can be read and tested apart from
 * the page.
 */

/** A moment's pictures, always in this order (C8-20, owner 2026-12-05): what was on the screen,
 * the candidate, the room. */
export const SLOTS = ["screen", "camera", "third_eye"] as const;
export type Slot = (typeof SLOTS)[number] | "other";

export const LOOK_AWAY = "GAZE_DEVIATION";
/** The desktop reports a blocked app once per process, so one app shows up as many alerts at
 * the same moment: alerts of one kind for one app this close together share a row. */
const SAME_MOMENT_MS = 60_000;

export interface Picture {
  item: EvidenceItem;
  url: string;
  slot: Slot;
}

export interface Moment {
  key: string;
  /** None for a picture that no event explains. */
  event: ProctorEvent | undefined;
  /** The alerts the moment stands for: more than one when an app's repeats were folded. */
  alerts: ProctorEvent[];
  pictures: Picture[];
}

export interface MomentGroup {
  /** The kind of event; null for the pictures that no listed event explains. */
  kind: string | null;
  severity: ProctorEvent["severity"];
  moments: Moment[];
}

/** The app an alert names (a blocked process's name), when it names one. */
export function appOf(event: ProctorEvent | undefined): string | null {
  const name = event?.details?.name;
  return typeof name === "string" && name ? name : null;
}

/** Whether an alert repeats a moment's: the same app at the same time, and nobody has judged
 * one of them differently (a row has one review). */
function repeats(moment: Moment, event: ProctorEvent): boolean {
  const app = appOf(event);
  return (
    app !== null &&
    moment.event !== undefined &&
    event.event !== LOOK_AWAY &&
    appOf(moment.event) === app &&
    moment.event.review_status === event.review_status &&
    Date.parse(event.started_at) - Date.parse(moment.event.started_at) <= SAME_MOMENT_MS
  );
}

function slotOf(item: EvidenceItem, event: ProctorEvent | undefined): Slot {
  const capture = item.ref?.capture;
  if (capture === "screen" || capture === "camera" || capture === "third_eye") return capture;
  return event?.source === "third_eye" ? "third_eye" : "other";
}

const byTime = (a: ProctorEvent, b: ProctorEvent) =>
  Date.parse(a.started_at) - Date.parse(b.started_at);

/** The events (but the kinds in `hidden`, which are shown elsewhere) in groups, the worst
 * first, with their pictures; pictures left over are a last group of their own. */
export function groupMoments(
  events: readonly ProctorEvent[],
  items: readonly EvidenceItem[],
  hidden: ReadonlySet<string> = new Set(),
): MomentGroup[] {
  const byId = new Map(events.map((event) => [event.id, event]));
  const taken = new Map<string, Picture[]>();
  for (const item of items) {
    if (!item.url || !item.content_type?.startsWith("image/")) continue;
    const event = item.event_id ? byId.get(item.event_id) : undefined;
    const key = item.event_id ?? item.id;
    const picture = { item, url: item.url, slot: slotOf(item, event) };
    taken.set(key, [...(taken.get(key) ?? []), picture]);
  }

  const listed = events.filter((event) => !hidden.has(event.event)).sort(byTime);
  const groups: MomentGroup[] = groupByKind(listed).map((group) => {
    const moments: Moment[] = [];
    for (const event of group.events) {
      const pictures = taken.get(event.id) ?? [];
      taken.delete(event.id);
      const into = moments.find((moment) => repeats(moment, event));
      if (!into) {
        moments.push({ key: event.id, event, alerts: [event], pictures: [...pictures] });
        continue;
      }
      into.alerts.push(event);
      const has = new Set(into.pictures.map((picture) => picture.slot));
      into.pictures.push(...pictures.filter((picture) => !has.has(picture.slot)));
    }
    return { kind: group.kind, severity: group.severity, moments };
  });

  // What is left belongs to an event that isn't listed, or to none: those share one row.
  const others: Moment[] = events
    .filter((event) => taken.has(event.id))
    .sort(byTime)
    .map((event) => ({
      key: event.id,
      event,
      alerts: [event],
      pictures: taken.get(event.id) ?? [],
    }));
  const loose = [...taken].flatMap(([key, pictures]) => (byId.has(key) ? [] : pictures));
  if (loose.length > 0) {
    others.push({ key: "loose", event: undefined, alerts: [], pictures: loose });
  }
  return others.length > 0
    ? [...groups, { kind: null, severity: "INFO", moments: others }]
    : groups;
}

export interface Tile {
  slot: Slot;
  picture: Picture | undefined;
}

/** A moment's tiles: the three sources in order, one without a picture where a source sent
 * nothing, then anything else it has. A moment without any picture has none, and pictures that
 * belong to no event are just themselves: nobody asked the other sources. */
export function tilesOf(moment: Moment): Tile[] {
  if (moment.pictures.length === 0 || !moment.event) {
    return moment.pictures.map((picture) => ({ slot: picture.slot, picture }));
  }
  const placed: Tile[] = SLOTS.map((slot) => ({
    slot,
    picture: moment.pictures.find((picture) => picture.slot === slot),
  }));
  const used = new Set(placed.map((tile) => tile.picture));
  return [
    ...placed,
    ...moment.pictures
      .filter((picture) => !used.has(picture))
      .map((picture) => ({ slot: picture.slot, picture })),
  ];
}
