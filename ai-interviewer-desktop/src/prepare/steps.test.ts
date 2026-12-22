import { describe, expect, it } from "vitest";
import { type Done, eyeCheckAsked, readyToStart, steps } from "./steps";

const none: Done = { devices: false, checks: false, terms: false, phone: false, eyes: false };

describe("the steps on the one page before the interview (owner, 2026-11-16)", () => {
  it("runs camera and microphone, the system check, the terms, then the phone, in that order", () => {
    expect(steps(none, "required")).toEqual([
      { id: "devices", state: "active" },
      { id: "checks", state: "locked" },
      { id: "terms", state: "locked" },
      { id: "phone", state: "locked" },
      { id: "eyes", state: "locked" },
    ]);
    expect(steps({ ...none, devices: true, checks: true }, "required").map((s) => s.state)).toEqual(
      ["done", "done", "active", "locked", "locked"],
    );
  });

  it("has no phone step when the interview doesn't use one", () => {
    expect(steps(none, "off").map((s) => s.id)).toEqual(["devices", "checks", "terms", "eyes"]);
  });

  it("can start only when every step is done", () => {
    const all: Done = { devices: true, checks: true, terms: true, phone: true, eyes: true };
    expect(readyToStart({ ...all, phone: false }, "required")).toBe(false);
    // The eye check is the last step, whatever its verdict (C8-16).
    expect(readyToStart({ ...all, eyes: false }, "off")).toBe(false);
    expect(readyToStart({ ...all, phone: false }, "off")).toBe(true);
    expect(readyToStart(all, "optional")).toBe(true);
  });

  it("has no eye check for an approved relaxed-gaze or assistive-technology need (C8-42)", () => {
    expect(steps(none, "off", false).map((s) => s.id)).toEqual(["devices", "checks", "terms"]);
    const rest: Done = { devices: true, checks: true, terms: true, phone: true, eyes: false };
    expect(readyToStart(rest, "required", false)).toBe(true);
    expect(readyToStart(rest, "required")).toBe(false);
    expect(eyeCheckAsked([])).toBe(true);
    expect(eyeCheckAsked(["extended_time", "text_answers"])).toBe(true);
    expect(eyeCheckAsked(["relaxed_gaze"])).toBe(false);
    expect(eyeCheckAsked(["breaks", "assistive_technology"])).toBe(false);
  });

  it("keeps a later step locked while an earlier one is undone again", () => {
    // The camera was lost after the check passed: back to the first step.
    expect(steps({ ...none, checks: true }, "off").map((s) => s.state)).toEqual([
      "active",
      "locked",
      "locked",
      "locked",
    ]);
  });
});
