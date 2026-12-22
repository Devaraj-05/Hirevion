import { describe, expect, it } from "vitest";
import contract from "../../../docs/api/contracts/gaze-calibration-cases.json";
import {
  type Calibration,
  calibratedDirection,
  judge,
  onScreen,
  quality,
  ReadingWindow,
  ScreenFit,
  SEEN_READINGS,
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

describe("the eye check's quality (C9): the server judges the same cases", () => {
  it.each(contract.cases)("$name", ({ corners, centre, quality: expected, verdict }) => {
    expect(quality(corners, centre)).toBeCloseTo(expected, 2);
    const said = judge(corners, centre);
    expect(said.verdict === "failed" ? said.reason : said.verdict).toBe(verdict);
  });
});

describe("whether the eye check still fits", () => {
  const calibration: Calibration = { corners: CORNERS, centre: look(0, 0) };
  const SECOND = 1_000;

  it("claims nothing until the screen has been looked at", () => {
    const fit = new ScreenFit();
    const away = look(3, 0);
    for (let n = 0; n < 50; n += 1) expect(fit.fits(n * 150, away, calibration)).toBe(false);
    for (let n = 0; n < SEEN_READINGS - 1; n += 1)
      fit.fits(8_000 + n * 150, look(0, 0), calibration);
    expect(fit.fits(10_000, look(0, 0), calibration)).toBe(true);
  });

  it("stops fitting when most of the last minute was off the screen", () => {
    const fit = new ScreenFit();
    let t = 0;
    const run = (seconds: number, reading: GazeReading) => {
      let fits = false;
      for (let n = 0; n < seconds; n += 1) {
        t += SECOND;
        fits = fit.fits(t, reading, calibration);
      }
      return fits;
    };
    expect(run(120, look(0.2, 0.1))).toBe(true);
    // Twenty seconds away is a look away, and may be said; more than half of a minute means the
    // candidate sits differently now.
    expect(run(20, look(2, 0))).toBe(true);
    expect(run(20, look(2, 0))).toBe(false);
    // Back in front of the screen as at the check: it fits again.
    expect(run(60, look(0, 0))).toBe(true);
  });
});

describe("where the candidate looks, against their eye check", () => {
  const calibration: Calibration = { corners: CORNERS, centre: look(0, 0) };

  it("has a place on the screen: from the candidate's right to their left, and down", () => {
    expect(onScreen(look(-1, -1), calibration)).toEqual({ x: 0, y: 0 });
    expect(onScreen(look(1, 1), calibration)).toEqual({ x: 1, y: 1 });
  });

  it("inside the screen is the centre", () => {
    expect(calibratedDirection(look(0.8, 0.8), calibration, false)).toBe("center");
  });

  it("well past an edge is away, to that side or down", () => {
    expect(calibratedDirection(look(2, 0), calibration, false)).toBe("left");
    expect(calibratedDirection(look(-2, 0), calibration, false)).toBe("right");
    expect(calibratedDirection(look(0, 2), calibration, false)).toBe("down");
    // Looking up above the screen is looking away too (owner, 2026-12-04; C8-20).
    expect(calibratedDirection(look(0, -2), calibration, false)).toBe("up");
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

  it("says how many readings it is from, and how still the eyes held", () => {
    const window = new ReadingWindow();
    for (const [t, h] of [
      [600, 0.1],
      [750, 0.5],
      [900, 0.1],
      [1_050, 0.2],
      [1_200, 0.1],
    ] as const) {
      window.add(t, look(h, 0), 1);
    }
    const point = window.median(1_000);
    expect(point?.samples).toBe(3);
    // The distances from the median 0.1 are 0, 0.4, 0, 0.1 and 0: their median is 0.
    expect(point?.spread).toBeCloseTo(0, 3);

    const moving = new ReadingWindow();
    for (let n = 0; n < 6; n += 1) moving.add(600 + n * 150, look(n * 0.3, 0), 1);
    expect(moving.median(1_000)?.spread).toBeGreaterThanOrEqual(0.3);
  });

  it("has nothing when no face was seen", () => {
    const window = new ReadingWindow();
    window.add(1_000, null, 0);
    window.add(1_050, look(0, 0), 0);
    expect(window.median(1_000)).toBeNull();
  });
});
