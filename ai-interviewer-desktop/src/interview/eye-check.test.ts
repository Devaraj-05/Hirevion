import { describe, expect, it } from "vitest";
import type { GazeReading } from "../vision/gaze";
import { clicked, eyeResult, NO_POINTS, withoutPoints } from "./eye-check";
import { calibrationOf, eyeCheckEvent } from "./eye-check-store";

const AT = "2026-12-22T09:00:00.000Z";
const look = (h: number, v: number): GazeReading => ({
  yaw: h * 0.12,
  pitch: 0.5 + v * 0.1,
  eyeX: 0,
  eyeY: 0,
});
const [TL, TR, BR, BL, C] = [look(1, -1), look(-1, -1), look(-1, 1), look(1, 1), look(0, 0)];

describe("the eye check's points (ADR-0104: it can't trap the candidate)", () => {
  it("moves on with a clear reading", () => {
    expect(clicked(NO_POINTS, TL)).toEqual({ taken: [TL], misses: 0 });
  });

  it("keeps the point after one miss and accepts it, flagged, after two", () => {
    const once = clicked(NO_POINTS, null);
    expect(once).toEqual({ taken: [], misses: 1 });
    expect(clicked(once, null)).toEqual({ taken: [null], misses: 0 });
  });

  it("counts each point's misses on their own", () => {
    expect(clicked(clicked(clicked(NO_POINTS, null), TL), null)).toEqual({
      taken: [TL],
      misses: 1,
    });
  });

  it("always ends, even when no click is ever read", () => {
    let points = NO_POINTS;
    let clicks = 0;
    while (points.taken.length < 5 && clicks < 100) {
      points = clicked(points, null);
      clicks += 1;
    }
    expect(clicks).toBe(10);
  });
});

describe("the eye check's result", () => {
  it("is judged as before when every point was read", () => {
    const check = eyeResult([TL, TR, BR, BL, C], AT);
    expect(check.verdict).toBe("passed");
    expect(calibrationOf(check)).not.toBeNull();
    expect(eyeCheckEvent(check, AT).details).not.toHaveProperty("unclear_points");
  });

  it("records which points were accepted without a reading", () => {
    const check = eyeResult([TL, null, BR, BL, null], AT);
    expect(check).toMatchObject({ verdict: "failed", reason: "unclear_points", unclear: [2, 5] });
    expect(calibrationOf(check)).toBeNull();
    const event = eyeCheckEvent(check, AT);
    expect(event.event).toBe("GAZE_CALIBRATION_FAILED");
    expect(event.details).toMatchObject({ reason: "unclear_points", unclear_points: [2, 5] });
  });

  it("records a skipped check in the same event, with its own reason", () => {
    const event = eyeCheckEvent(withoutPoints("skipped", AT), AT);
    expect(event.event).toBe("GAZE_CALIBRATION_FAILED");
    expect(event.details).toMatchObject({ reason: "skipped", corners: null, centre: null });
  });
});
