import { describe, expect, it } from "vitest";
import {
  type Calibration,
  calibratedDirection,
  judge,
  ReadingWindow,
  type Targets,
} from "./calibration";
import type { GazeReading } from "./gaze";

/** A reading looking `h` sideways (positive: the candidate's left) and `v` down (negative: up). */
const look = (h: number, v: number): GazeReading => ({
  yaw: h * 0.12,
  pitch: 0.5 + v * 0.1,
  eyeX: 0,
  eyeY: 0,
});

// The corners as the candidate sees the screen: top-left is to their left and up.
const CORNERS: Targets = {
  topLeft: look(1, -1),
  topRight: look(-1, -1),
  bottomRight: look(-1, 1),
  bottomLeft: look(1, 1),
};

describe("the eye check's verdict (C8-16)", () => {
  it("passes a centre between the corners", () => {
    expect(judge(CORNERS, look(0.1, -0.1))).toEqual({ verdict: "passed" });
  });

  it("fails a centre near an edge: the candidate wasn't looking at the middle", () => {
    expect(judge(CORNERS, look(0.9, 0))).toEqual({ verdict: "failed", reason: "not_centred" });
    expect(judge(CORNERS, look(0, 0.95))).toEqual({ verdict: "failed", reason: "not_centred" });
  });

  it("can't place the centre when the corners were all looked at the same way", () => {
    const still: Targets = {
      topLeft: look(0.05, 0),
      topRight: look(0, 0),
      bottomRight: look(0, 0.05),
      bottomLeft: look(0.05, 0.05),
    };
    expect(judge(still, look(0, 0))).toEqual({ verdict: "failed", reason: "corners_too_close" });
  });
});

describe("where the candidate looks, against their eye check", () => {
  const calibration: Calibration = { corners: CORNERS, centre: look(0, 0) };

  it("inside the screen is the centre", () => {
    expect(calibratedDirection(look(0.8, 0.8), calibration, false)).toBe("center");
  });

  it("well past an edge is away, to that side or down", () => {
    expect(calibratedDirection(look(2, 0), calibration, false)).toBe("left");
    expect(calibratedDirection(look(-2, 0), calibration, false)).toBe("right");
    expect(calibratedDirection(look(0, 2), calibration, false)).toBe("down");
    // Looking up above the screen isn't one of the directions the server knows.
    expect(calibratedDirection(look(0, -2), calibration, false)).toBe("center");
  });

  it("needs a clear look back to stop being away", () => {
    // Just past the edge's margin: away when coming from the screen, still away when coming back.
    expect(calibratedDirection(look(1.48, 0), calibration, false)).toBe("center");
    expect(calibratedDirection(look(1.48, 0), calibration, true)).toBe("left");
  });
});

describe("a click's reading", () => {
  it("is the median of one-face readings from just before to just after the click", () => {
    const window = new ReadingWindow();
    window.add(890, look(5, 5), 1); // too early
    window.add(1_000, look(0.1, 0), 1);
    window.add(1_100, look(0.3, 0), 1);
    window.add(1_200, look(0.2, 0), 2); // two faces: not counted
    window.add(1_250, look(0.2, 0), 1);
    window.add(1_410, look(5, 5), 1); // too late
    expect(window.median(1_100)?.yaw).toBeCloseTo(0.2 * 0.12);
  });

  it("has nothing when no face was seen", () => {
    const window = new ReadingWindow();
    window.add(1_000, null, 0);
    window.add(1_050, look(0, 0), 0);
    expect(window.median(1_000)).toBeNull();
  });
});
