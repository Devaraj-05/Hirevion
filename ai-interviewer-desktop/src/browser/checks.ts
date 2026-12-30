import type { CheckResult } from "../checks/types";
import type { ScreenShare } from "./screen-share";
import { say } from "./texts";

/**
 * The computer checks a page can answer. What it can't is `skipped`, which the server takes from a
 * browser and keeps as "not checked in a browser"; it is never sent as a pass (ADR-0164).
 */

/** The value of `screen_capture` where the browser doesn't say what is shared; the server's
 * `interviews/browser.py` reads it. */
export const SURFACE_UNKNOWN = "surface-unknown";
/** The recordings of an hour, should the connection be gone for all of it, are about 800 MB; ten
 * minutes' worth is the least to begin with. */
const LEAST_ROOM_BYTES = 150_000_000;

export interface Computer {
  os: string;
  /** `screen.isExtended`: whether there is a second screen, where the browser tells. */
  extended: boolean | null;
  cores: number | null;
  /** `navigator.deviceMemory`, rounded by the browser; Chrome and Edge only. */
  memoryGb: number | null;
  roomBytes: number | null;
}

export async function lookAtComputer(os: string): Promise<Computer> {
  const { isExtended } = screen as Screen & { isExtended?: boolean };
  const { deviceMemory } = navigator as Navigator & { deviceMemory?: number };
  const room = await navigator.storage?.estimate?.().catch(() => null);
  return {
    os,
    extended: isExtended ?? null,
    cores: navigator.hardwareConcurrency || null,
    memoryGb: deviceMemory ?? null,
    roomBytes: room?.quota === undefined ? null : room.quota - (room.usage ?? 0),
  };
}

export function computerChecks(computer: Computer): CheckResult[] {
  const known = (check: string, value: string | null): CheckResult =>
    value === null ? { check, status: "skipped" } : { check, status: "pass", value };
  const displays: CheckResult = computer.extended
    ? {
        check: "displays",
        status: "fail",
        value: "more than one",
        detail: say("checks.secondScreen"),
      }
    : known("displays", computer.extended === null ? null : "1");
  const { roomBytes } = computer;
  const disk: CheckResult =
    roomBytes !== null && roomBytes < LEAST_ROOM_BYTES
      ? {
          check: "disk",
          status: "fail",
          value: `${Math.round(roomBytes / 1_000_000)} MB`,
          detail: say("checks.noRoom"),
        }
      : known("disk", roomBytes === null ? null : `${Math.round(roomBytes / 1_000_000)} MB`);
  return [
    { check: "os", status: "pass", value: computer.os },
    displays,
    known("cpu", computer.cores === null ? null : `${computer.cores} cores`),
    known("memory", computer.memoryGb === null ? null : `${computer.memoryGb} GB or more`),
    disk,
  ];
}

/** Asks for the whole screen, and keeps it shared for the interview: one question, not two. */
export async function screenCheck(share: ScreenShare): Promise<CheckResult> {
  const shared = await share.want();
  if (!shared) {
    return { check: "screen_capture", status: "fail", detail: say("checks.notShared") };
  }
  const { width, height } = shared.track.getSettings();
  return {
    check: "screen_capture",
    status: "pass",
    value: shared.surface === "unknown" ? SURFACE_UNKNOWN : `${width ?? 0}x${height ?? 0}`,
  };
}
