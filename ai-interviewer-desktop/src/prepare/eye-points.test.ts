import { describe, expect, it } from "vitest";
import type { GazeReading } from "../vision/gaze";
import { afterClick, isFinished, outcome, skippedOutcome, startPoints } from "./eye-points";

const look = (yaw: number, pitch: number): GazeReading => ({ yaw, pitch, eyeX: 0, eyeY: 0 });
// A candidate who looks at every point: the four corners, then the middle.
const GOOD = [look(0.12, 0.4), look(-0.12, 0.4), look(-0.12, 0.6), look(0.12, 0.6), look(0, 0.5)];

function clickAll(readings: (GazeReading | null)[]) {
  return readings.reduce((points, reading) => afterClick(points, reading), startPoints());
}

describe("the eye check's five points (C8-42: it always finishes)", () => {
  it("moves to the next point once a point is read", () => {
    const points = afterClick(startPoints(), GOOD[0] ?? null);
    expect(points.index).toBe(1);
    expect(points.misses).toBe(0);
    expect(points.last).toBe("taken");
  });

  it("keeps the point after one miss, and asks again", () => {
    const points = afterClick(startPoints(), null);
    expect(points.index).toBe(0);
    expect(points.misses).toBe(1);
    expect(points.last).toBe("missed");
  });

  it("moves on after a second miss on the same point, so nobody is stuck", () => {
    const points = afterClick(afterClick(startPoints(), null), null);
    expect(points.index).toBe(1);
    expect(points.misses).toBe(0);
    expect(points.taken).toEqual([null]);
    expect(points.last).toBe("moved-on");
  });

  it("finishes after the fifth point, read or not", () => {
    expect(isFinished(clickAll(GOOD.slice(0, 4)))).toBe(false);
    expect(isFinished(clickAll(GOOD))).toBe(true);
    expect(isFinished(clickAll([null, null, null, null, null, null, null, null, null, null]))).toBe(
      true,
    );
  });

  it("judges five readings as before (C8-16)", () => {
    const result = outcome(clickAll(GOOD));
    expect(result.verdict).toBe("passed");
    expect(result.corners?.topLeft).toEqual(GOOD[0]);
    expect(result.centre).toEqual(GOOD[4]);
  });

  it("fails as unclear when any point couldn't be read, without a calibration", () => {
    const result = outcome(clickAll([GOOD[0] ?? null, null, null, ...GOOD.slice(1)]));
    expect(result).toEqual({ verdict: "failed", reason: "unclear", corners: null, centre: null });
  });

  it("fails as skipped when the candidate skips it", () => {
    expect(skippedOutcome()).toEqual({
      verdict: "failed",
      reason: "skipped",
      corners: null,
      centre: null,
    });
  });
});
