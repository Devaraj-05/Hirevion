import { describe, expect, it } from "vitest";
import type { Calibration } from "./calibration";
import type { GazeReading } from "./gaze";
import { clearReading, GAZE_MIN_LUMA, GazeJudge } from "./gaze-judge";

const look = (h: number, v: number): GazeReading => ({
  yaw: h * 0.12,
  pitch: 0.5 + v * 0.1,
  eyeX: 0,
  eyeY: 0,
});
const PASSED: Calibration = {
  corners: {
    topLeft: look(1, -1),
    topRight: look(-1, -1),
    bottomRight: look(-1, 1),
    bottomLeft: look(1, 1),
  },
  centre: look(0, 0),
};

/** A judge that has seen the candidate look at the screen for two seconds, up to `t` 2000. */
function settled(calibration: Calibration | null = PASSED, measured = true): GazeJudge {
  const judge = new GazeJudge(calibration, measured);
  for (let t = 0; t < 2_000; t += 100) judge.look(t, look(0, 0), 1);
  return judge;
}

describe("where the candidate looks (C9: a claim needs a good eye check)", () => {
  it("names the side once the screen has been looked at", () => {
    const judge = settled();
    expect(judge.measuring).toBe(true);
    expect(judge.look(2_000, look(0, 0), 1)).toBe("center");
    expect(judge.look(2_100, look(0, 2), 1)).toBe("down");
  });

  it("is not measured without a passed eye check, or when the session agreed not to", () => {
    const flat = { ...PASSED, centre: look(0.95, 0) };
    for (const judge of [settled(null), settled(flat), settled(PASSED, false)]) {
      expect(judge.measuring).toBe(false);
      expect(judge.look(2_100, look(0, 2), 1)).toBeNull();
    }
  });

  it("holds a direction for half a second without a reading, then says nothing", () => {
    const judge = settled();
    judge.look(2_000, look(2, 0), 1);
    expect(judge.look(2_400, null, 1)).toBe("left");
    expect(judge.look(2_600, null, 1)).toBeNull();
  });

  it("reads nobody's eyes when two faces are in view", () => {
    const judge = settled();
    expect(judge.look(2_700, look(2, 0), 2)).toBeNull();
  });
});

describe("a picture too dark for the eyes", () => {
  const room = (meanLuma: number) => ({ meanLuma, stdLuma: 0.1, edgeEnergy: 0.02 });

  it("gives no reading, in the eye check and in the interview", () => {
    expect(clearReading(look(0, 0), room(GAZE_MIN_LUMA - 0.01))).toBeNull();
    expect(clearReading(look(0, 0), room(GAZE_MIN_LUMA))).toEqual(look(0, 0));
    expect(clearReading(look(0, 0), null)).toEqual(look(0, 0));
    expect(clearReading(null, room(0.5))).toBeNull();
  });
});
