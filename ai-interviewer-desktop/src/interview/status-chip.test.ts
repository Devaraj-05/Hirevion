import { describe, expect, it } from "vitest";
import { type Indicators, indicators } from "./health";
import { statusChip } from "./status-chip";

const fine: Indicators = {
  camera: "ok",
  face: "ok",
  microphone: "ok",
  screen: "ok",
  phone: "ok",
};

describe("the top bar's problem in words (C8-42: the Words Too Rule)", () => {
  it("says nothing while everything works, or when the interview uses no phone", () => {
    expect(statusChip(fine, "connected", false)).toBeNull();
    expect(statusChip({ ...fine, phone: null }, "connected", false)).toBeNull();
    // An approved text mode isn't a problem.
    expect(statusChip(fine, "off", false)).toBeNull();
  });

  it("calls a stopped recording a recording problem, once", () => {
    // The camera, microphone and screen icons all follow the recording. "Microphone problem"
    // would tell a candidate the interviewer can't hear them, which isn't so.
    const recording = indicators(new Set(["recording"]), "connected");
    expect(statusChip(recording, "connected", false)).toEqual({ key: "recording", more: 0 });
  });

  it("tells the screen check from the recording", () => {
    const screen = indicators(new Set(["proctoring"]), "connected");
    expect(statusChip(screen, "connected", false)).toEqual({ key: "screen", more: 0 });
  });

  it("puts what the candidate can act on first, and counts the rest", () => {
    const all = indicators(new Set(["recording", "vision", "proctoring"]), "disconnected");
    expect(statusChip(all, "off", true)).toEqual({ key: "voice", more: 3 });
    expect(statusChip(all, "connected", false)).toEqual({ key: "phone", more: 2 });
  });

  it("says it is connecting or reconnecting before anything about the checks", () => {
    const starting = indicators(null, null);
    expect(statusChip(starting, "connecting", false)).toEqual({ key: "connecting", more: 0 });
    const down = indicators(new Set(["vision"]), "connected");
    expect(statusChip(down, "reconnecting", false)).toEqual({ key: "reconnecting", more: 1 });
  });

  it("only says the checks are starting when nothing is wrong", () => {
    expect(statusChip(indicators(null, "connected"), "connected", false)).toEqual({
      key: "starting",
      more: 0,
    });
    const phone = indicators(null, "disconnected");
    expect(statusChip(phone, "connected", false)).toEqual({ key: "phone", more: 0 });
  });
});
