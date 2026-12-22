import { describe, expect, it } from "vitest";
import { LOOK_AWAY_MS, LookAway, lookOf, NUDGE_EVERY_MS } from "./look-away";

describe("the look-away warning (C8-16, owner 2026-12-02)", () => {
  it("waits 10 s of looking away, as the server does (C8-43), then warns until the candidate looks back", () => {
    const rule = new LookAway();
    expect(LOOK_AWAY_MS).toBe(10_000);
    expect(rule.update(0, "away")).toBeNull();
    expect(rule.update(LOOK_AWAY_MS - 1, "away")).toBeNull();
    expect(rule.update(LOOK_AWAY_MS, "away")).toBe("GAZE_DEVIATION");
    expect(rule.update(LOOK_AWAY_MS + 500, "away")).toBe("GAZE_DEVIATION");
    expect(rule.update(LOOK_AWAY_MS + 600, "ok")).toBeNull();
  });

  it("asks a candidate it can't see to stay in view", () => {
    const rule = new LookAway();
    rule.update(0, "no_face");
    expect(rule.update(LOOK_AWAY_MS, "no_face")).toBe("FACE_ABSENT");
  });

  it("says the same thing at most once every 30 s", () => {
    const rule = new LookAway();
    rule.update(0, "away");
    expect(rule.update(LOOK_AWAY_MS, "away")).toBe("GAZE_DEVIATION");
    rule.update(LOOK_AWAY_MS + 100, "ok");
    rule.update(LOOK_AWAY_MS + 200, "away");
    expect(rule.update(2 * LOOK_AWAY_MS + 200, "away")).toBeNull();
    expect(rule.update(LOOK_AWAY_MS + NUDGE_EVERY_MS, "away")).toBe("GAZE_DEVIATION");
  });

  it("starts the 10 s again when the look changes", () => {
    const rule = new LookAway();
    rule.update(0, "away");
    rule.update(2_000, "ok");
    expect(rule.update(4_000, "away")).toBeNull();
    expect(rule.update(4_000 + LOOK_AWAY_MS, "away")).toBe("GAZE_DEVIATION");
  });
});

describe("a frame's look", () => {
  it("is no face, away or fine", () => {
    expect(lookOf(0, null)).toBe("no_face");
    expect(lookOf(1, "left")).toBe("away");
    expect(lookOf(1, "down")).toBe("away");
    expect(lookOf(1, "center")).toBe("ok");
    // No gaze reading (the landmarker didn't run): no claim.
    expect(lookOf(1, null)).toBe("ok");
    // Two faces is the server's business, not a look-away.
    expect(lookOf(2, "left")).toBe("ok");
  });
});
