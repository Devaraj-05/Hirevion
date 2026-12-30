import { describe, expect, it } from "vitest";
import { type Done, eyeCheckAsked, readyToStart, steps } from "./steps";

const none: Done = {
  devices: false,
  identity: false,
  checks: false,
  terms: false,
  phone: false,
  eyes: false,
};

describe("the steps on the one page before the interview (owner, 2026-11-16)", () => {
  it("asks for the terms before anything looks at the candidate or their computer (C8-43)", () => {
    expect(steps(none, "required")).toEqual([
      { id: "terms", state: "active" },
      { id: "devices", state: "locked" },
      { id: "checks", state: "locked" },
      { id: "phone", state: "locked" },
      { id: "eyes", state: "locked" },
    ]);
    expect(steps({ ...none, terms: true, devices: true }, "required").map((s) => s.state)).toEqual([
      "done",
      "done",
      "active",
      "locked",
      "locked",
    ]);
  });

  it("has no phone step when the interview doesn't use one", () => {
    expect(steps(none, "off").map((s) => s.id)).toEqual(["terms", "devices", "checks", "eyes"]);
  });

  it("can start only when every step is done", () => {
    const all: Done = {
      ...none,
      devices: true,
      checks: true,
      terms: true,
      phone: true,
      eyes: true,
    };
    expect(readyToStart({ ...all, phone: false }, "required")).toBe(false);
    // The eye check is the last step, whatever its verdict (C8-16).
    expect(readyToStart({ ...all, eyes: false }, "off")).toBe(false);
    expect(readyToStart({ ...all, phone: false }, "off")).toBe(true);
    expect(readyToStart(all, "optional")).toBe(true);
  });

  it("has no eye check for an approved relaxed-gaze or assistive-technology need (C8-42)", () => {
    expect(steps(none, "off", false).map((s) => s.id)).toEqual(["terms", "devices", "checks"]);
    const rest: Done = { ...none, devices: true, checks: true, terms: true, phone: true };
    expect(readyToStart(rest, "required", false)).toBe(true);
    expect(readyToStart(rest, "required")).toBe(false);
    expect(eyeCheckAsked([])).toBe(true);
    expect(eyeCheckAsked(["extended_time", "breaks"])).toBe(true);
    expect(eyeCheckAsked(["relaxed_gaze"])).toBe(false);
    expect(eyeCheckAsked(["breaks", "assistive_technology"])).toBe(false);
  });

  it("asks for the photos after the camera is allowed, only when they're wanted (ADR-0162)", () => {
    expect(steps(none, "off", true, true).map((s) => s.id)).toEqual([
      "terms",
      "devices",
      "identity",
      "checks",
      "eyes",
    ]);
    const rest: Done = { ...none, devices: true, checks: true, terms: true, eyes: true };
    expect(readyToStart(rest, "off", true, true)).toBe(false);
    expect(readyToStart({ ...rest, identity: true }, "off", true, true)).toBe(true);
    expect(readyToStart(rest, "off")).toBe(true);
  });

  it("keeps a later step locked while an earlier one is undone again", () => {
    // The camera was lost after the check passed: back to that step.
    expect(steps({ ...none, terms: true, checks: true }, "off").map((s) => s.state)).toEqual([
      "done",
      "active",
      "locked",
      "locked",
    ]);
  });
});
