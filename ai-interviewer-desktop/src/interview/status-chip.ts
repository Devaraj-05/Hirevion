import type { Indicators } from "./health";
import type { Connection } from "./orb-state";

/**
 * What the top bar writes when something isn't working (C8-42, DESIGN.md's Words Too Rule). It
 * names what is really wrong: the camera, microphone and screen icons all follow the one
 * recording, so three of them down is one recording problem, and never "the interviewer can't
 * hear you", which only the voice connection decides.
 */
export type ChipKey =
  | "voice"
  | "reconnecting"
  | "connecting"
  | "phone"
  | "recording"
  | "screen"
  | "face"
  | "starting";

export interface StatusChip {
  key: ChipKey;
  /** How many other problems there are. */
  more: number;
}

/** The one thing to say, or null while everything works: first what the candidate can act on or
 * is waiting for, then what the app is mending by itself. */
export function statusChip(
  health: Indicators,
  connection: Connection,
  voiceFailed: boolean,
): StatusChip | null {
  const recording = health.camera === "problem" || health.microphone === "problem";
  const wrong: ChipKey[] = [];
  if (voiceFailed) wrong.push("voice");
  if (connection === "reconnecting") wrong.push("reconnecting");
  if (health.phone === "problem") wrong.push("phone");
  if (recording) wrong.push("recording");
  else if (health.screen === "problem") wrong.push("screen");
  if (health.face === "problem") wrong.push("face");

  const [first] = wrong;
  if (first) return { key: first, more: wrong.length - 1 };
  if (connection === "connecting") return { key: "connecting", more: 0 };
  return Object.values(health).includes("starting") ? { key: "starting", more: 0 } : null;
}
