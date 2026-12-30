/**
 * What needs the candidate's attention during the interview, in one place that every layout has
 * (C8-42): under the top bar, a coding question included, where these used to disappear with the
 * interviewer's card.
 */
export type NoticeKind =
  | "reconnecting"
  /** The interviewer's voice went missing for a moment and is back (Q21). */
  | "gap"
  | "sound"
  /** The interview waits, its clock stopped, for the person they asked for help (ADR-0116). */
  | "waiting"
  /** No interviewer is in the room yet, or the one before crashed: another is on the way. */
  | "interviewer"
  /** That person answered. */
  | "answer"
  /** Joined, but the microphone didn't open: the interviewer can't hear them. */
  | "microphone"
  | "phone"
  | "services"
  /** A reminder from the proctoring engine. */
  | "nudge"
  /** The app's own look-away reminder. */
  | "look";

export interface StageNotice {
  kind: NoticeKind;
  text: string;
  /** Something the candidate must press, such as "Turn on sound". */
  action?: { label: string; run: () => void };
}

/** The most shown at once: more would push the question down the screen. */
export const NOTICES_MAX = 2;

/** The kinds open `now`, newest first: one that wasn't in `before` goes to the front. */
export function arrange(before: readonly NoticeKind[], now: readonly NoticeKind[]): NoticeKind[] {
  const kept = before.filter((kind) => now.includes(kind));
  const fresh = now.filter((kind) => !before.includes(kind));
  return [...fresh, ...kept];
}

/** The newest notices, two at most. One with something to press is never the one left out. */
export function shownNotices(
  all: readonly StageNotice[],
  order: readonly NoticeKind[],
): StageNotice[] {
  const newest = order.flatMap((kind) => all.find((notice) => notice.kind === kind) ?? []);
  const pressed = newest.filter((notice) => notice.action).slice(0, NOTICES_MAX);
  const room = NOTICES_MAX - pressed.length;
  const others = newest.filter((notice) => !notice.action).slice(0, room);
  return newest.filter((notice) => pressed.includes(notice) || others.includes(notice));
}

const QUIET: readonly NoticeKind[] = ["reconnecting", "gap", "look", "waiting", "interviewer"];

/** A problem interrupts a screen reader; news that mends itself, or a reminder, waits its turn. */
export function noticeRole(kind: NoticeKind): "status" | "alert" {
  return QUIET.includes(kind) ? "status" : "alert";
}
