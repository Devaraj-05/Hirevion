import { describe, expect, it } from "vitest";
import {
  anglesTo,
  type GazeCase,
  measure,
  measureAll,
  type Screen,
  takeCheck,
  trueDirection,
} from "./gaze-eval";
import { NEVER_MEASURED, people } from "./gaze-people";
import { parseGazeRecordings } from "./gaze-recordings";

const SCREEN: Screen = { widthCm: 34.5, heightCm: 19.4, distanceCm: 55, cameraAboveCm: 1 };

const only = (profile: string, minutes = 12): GazeCase => {
  const [person] = [...people({ each: 1, minutes, profiles: [profile] })];
  if (!person) throw new Error("nobody generated");
  return person;
};

describe("known places", () => {
  it("are angles from the camera: left and down are positive", () => {
    const corner = anglesTo({ x: 0, y: 1 }, SCREEN);
    expect(corner.left).toBeCloseTo(17.4, 1);
    expect(corner.down).toBeCloseTo(20.4, 1);
    expect(anglesTo({ x: 0.5, y: 0 }, SCREEN).left).toBeCloseTo(0, 5);
  });

  it("have a side, except just past the edge where either answer is right", () => {
    expect(trueDirection({ x: 0.2, y: 0.9 })).toBe("center");
    expect(trueDirection({ x: -0.1, y: 0.5 })).toBeNull();
    expect(trueDirection({ x: -0.5, y: 0.5 })).toBe("left");
    expect(trueDirection({ x: 1.6, y: 0.5 })).toBe("right");
    expect(trueDirection({ x: 0.5, y: 1.6 })).toBe("down");
    expect(trueDirection({ x: 0.5, y: -0.6 })).toBe("up");
  });
});

describe("the gaze measurement over generated people", () => {
  it("is the same every time for the same seed", () => {
    expect(measure(only("typical", 3))).toEqual(measure(only("typical", 3)));
  });

  it("reads a typical candidate's gaze to a few degrees and never invents a look away", () => {
    const result = measure(only("typical"));
    expect(result.passed).toBe(true);
    expect(result.measuredShare).toBeGreaterThan(0.9);
    expect(result.errorDegrees?.median).toBeLessThan(5);
    expect(result.falseLookAways).toBe(0);
    expect(result.found).toBe(result.longLooks);
    expect(result.longLooks).toBeGreaterThan(0);
  });

  it.each(NEVER_MEASURED)("claims nothing for: %s", (profile) => {
    const result = measure(only(profile));
    expect(result.passed).toBe(false);
    expect(result.measuredShare).toBe(0);
    expect(result.falseLookAways).toBe(0);
    expect(result.found).toBe(0);
  });

  it("stops claiming once somebody has moved so far that the eye check doesn't fit", () => {
    const result = measure(only("moves after the check", 30));
    expect(result.passed).toBe(true);
    // Measured before the move (30 % of the way in), and hardly after it.
    expect(result.measuredShare).toBeLessThan(0.5);
    // What was reported while the eye check still seemed to fit was taken back.
    expect(result.falseLookAways).toBe(0);
  });

  it("keeps a minute's look away from somebody who comes back to the screen", () => {
    const result = measure(only("reads elsewhere for a minute", 30));
    expect(result.found).toBe(result.longLooks);
    expect(result.longLooks).toBeGreaterThan(1);
    expect(result.takenBack).toBe(0);
    expect(result.falseLookAways).toBe(0);
  });

  it("sums people per profile, and shows what weaker eye checks would have claimed", () => {
    const report = measureAll(
      people({ each: 2, minutes: 3, profiles: ["typical", "careless eye check"] }),
    );
    expect(report.people).toBe(4);
    expect(report.profiles.map((profile) => profile.profile)).toEqual([
      "typical",
      "careless eye check",
    ]);
    expect(report.quality.reduce((sum, band) => sum + band.people, 0)).toBe(4);
  });
});

describe("recorded eye movement", () => {
  /** A generated person written as a recording: the same six points, the same result. */
  const recording = (person: GazeCase, change: Record<string, unknown> = {}) => {
    const frames = (all: Iterable<{ t: number; landmarks: readonly unknown[] }>) =>
      Array.from(all as GazeCase["frames"], (frame) => ({
        t: frame.t,
        luma: frame.luma,
        points: Object.fromEntries(
          Object.entries(frame.landmarks).map(([index, { x, y }]) => [index, [x, y]]),
        ),
        shapes: Object.fromEntries(frame.shapes.map((s) => [s.categoryName, s.score])),
      }));
    return {
      version: 1,
      recordings: [
        {
          id: "volunteer-1",
          tags: ["glasses", "day light"],
          consent: "signed 2026-12-22, stays on the owner's computer",
          source: "recorder.html",
          screen: { width_cm: 34.5, height_cm: 19.4, distance_cm: 55, camera_above_cm: 1 },
          clicks: person.check?.clicks ?? [],
          check: person.check ? frames(person.check.frames) : [],
          frames: frames(person.frames),
          looks: person.looks.map(({ start, end, at }) => ({ start, end, ...at })),
          ...change,
        },
      ],
    };
  };

  it("measures like the frames it was made from", () => {
    const [replayed] = parseGazeRecordings(recording(only("typical", 6)));
    if (!replayed) throw new Error("nothing parsed");
    expect(replayed.profile).toBe("glasses, day light");
    const { id: _a, profile: _b, ...result } = measure(replayed);
    const { id: _c, profile: _d, ...original } = measure(only("typical", 6));
    expect(result).toEqual(original);
  });

  it("needs consent, a source and five clicks, and holds no other face point", () => {
    const person = only("no eye check", 1);
    expect(() => parseGazeRecordings(recording(person, { consent: "" }))).toThrow(/consent/);
    expect(() => parseGazeRecordings(recording(person, { source: undefined }))).toThrow(/source/);
    expect(() => parseGazeRecordings(recording(person, { clicks: [1, 2] }))).toThrow(/five clicks/);
    const more = { t: 0, luma: 0.4, points: { 10: [0.5, 0.2] }, shapes: {} };
    expect(() => parseGazeRecordings(recording(person, { frames: [more] }))).toThrow(/face point/);
    expect(() => parseGazeRecordings({ version: 2 })).toThrow(/version/);
  });

  it("has nothing to judge against when a point of the eye check couldn't be read", () => {
    const person = only("one eye", 1);
    expect(person.check && takeCheck(person.check)).toBeNull();
  });
});
