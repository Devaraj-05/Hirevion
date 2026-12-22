import { describe, expect, it } from "vitest";
import { EYES_APART, readingFromLandmarks } from "./gaze";

/** A frontal face: eyes level at y 0.4, nose tip centred at 0.5, chin at 0.7, cheeks at 0.35/0.65. */
function face(noseX = 0.5, noseY = 0.52): { x: number; y: number; z: number }[] {
  const points = Array.from({ length: 478 }, () => ({ x: 0.5, y: 0.5, z: 0 }));
  points[1] = { x: noseX, y: noseY, z: 0 };
  points[234] = { x: 0.35, y: 0.45, z: 0 };
  points[454] = { x: 0.65, y: 0.45, z: 0 };
  points[33] = { x: 0.42, y: 0.4, z: 0 };
  points[263] = { x: 0.58, y: 0.4, z: 0 };
  points[152] = { x: 0.5, y: 0.7, z: 0 };
  return points;
}

const shapes = (values: Record<string, number> = {}) =>
  Object.entries(values).map(([categoryName, score]) => ({ categoryName, score }));

describe("readingFromLandmarks", () => {
  it("reads a frontal face as centred", () => {
    const reading = readingFromLandmarks(face(), shapes());
    expect(reading?.yaw).toBeCloseTo(0, 5);
    expect(reading?.pitch).toBeCloseTo(0.4, 5);
    expect(reading?.eyeX).toBe(0);
  });

  it("reads the nose toward the picture's right as the candidate turning to their left", () => {
    expect(readingFromLandmarks(face(0.6), shapes())?.yaw).toBeGreaterThan(0.2);
  });

  it("reads the eyes looking out of the left eye and into the right as looking left", () => {
    const reading = readingFromLandmarks(
      face(),
      shapes({ eyeLookOutLeft: 0.7, eyeLookInRight: 0.7 }),
    );
    expect(reading?.eyeX).toBeCloseTo(0.7, 5);
  });

  it("reads eyes looking down", () => {
    const reading = readingFromLandmarks(
      face(),
      shapes({ eyeLookDownLeft: 0.6, eyeLookDownRight: 0.8 }),
    );
    expect(reading?.eyeY).toBeCloseTo(0.7, 5);
  });

  it("can't read eyes that look different ways: a squint, or a glare on one lens (C9)", () => {
    const squint = shapes({ eyeLookOutLeft: EYES_APART + 0.1 });
    expect(readingFromLandmarks(face(), squint)).toBeNull();
    const nearly = shapes({ eyeLookOutLeft: 0.5, eyeLookInRight: 0.3 });
    expect(readingFromLandmarks(face(), nearly)?.eyeX).toBeCloseTo(0.4, 5);
  });

  it("can't read one eye alone: the other is covered, closed or not used (C9)", () => {
    expect(readingFromLandmarks(face(), shapes({ eyeBlinkLeft: 0.9 }))).toBeNull();
    expect(
      readingFromLandmarks(face(), shapes({ eyeBlinkLeft: 0.4, eyeBlinkRight: 0.2 })),
    ).not.toBeNull();
  });

  it("doesn't take a blink for a look down (C9)", () => {
    const blink = shapes({
      eyeBlinkLeft: 0.95,
      eyeBlinkRight: 0.9,
      eyeLookDownLeft: 0.7,
      eyeLookDownRight: 0.7,
    });
    expect(readingFromLandmarks(face(), blink)).toBeNull();
  });

  it("can't read a face without its landmarks", () => {
    expect(readingFromLandmarks([], shapes())).toBeNull();
  });
});
