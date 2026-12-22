import type { Blendshape, Point } from "../gaze";
import type { GazeCase, GazeFrame, Screen, TrueLook } from "./gaze-eval";

/**
 * Recorded eye movement to measure (C9): what `recorder.html` saves when a consenting volunteer
 * looks at moving numbers. A recording holds six face points and the eye blendshapes per frame,
 * never a picture, and says who agreed to what. Format and how to record:
 * `docs/evals/recording-guide.md`.
 *
 * `{ version: 1, recordings: [{ id, tags, consent, source, screen, clicks, check, frames,
 * looks }] }`
 */

/** The only face points a recording may hold: `gaze.ts` reads no others, and six points can't
 * show who somebody is. */
export const RECORDED_POINTS: readonly number[] = [1, 33, 152, 234, 263, 454];

type Json = Record<string, unknown>;

function object(value: unknown, what: string): Json {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new Error(`${what} must be an object`);
  }
  return value as Json;
}

function list(value: unknown, what: string): unknown[] {
  if (!Array.isArray(value)) throw new Error(`${what} must be a list`);
  return value;
}

function number(value: unknown, what: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`${what} must be a number`);
  }
  return value;
}

function text(value: unknown, what: string): string {
  if (typeof value !== "string" || value.trim() === "") throw new Error(`${what} is missing`);
  return value;
}

function parseScreen(value: unknown): Screen {
  const screen = object(value, "screen");
  const size = (key: string) => {
    const cm = number(screen[key], `screen.${key}`);
    if (cm <= 0) throw new Error(`screen.${key} must be more than 0`);
    return cm;
  };
  return {
    widthCm: size("width_cm"),
    heightCm: size("height_cm"),
    distanceCm: size("distance_cm"),
    cameraAboveCm: number(screen.camera_above_cm, "screen.camera_above_cm"),
  };
}

function parseFrame(value: unknown): GazeFrame {
  const frame = object(value, "frame");
  const points = object(frame.points, "frame.points");
  const landmarks: Point[] = [];
  for (const [key, place] of Object.entries(points)) {
    const index = Number(key);
    if (!RECORDED_POINTS.includes(index)) {
      throw new Error(`face point ${key} isn't one a recording may hold`);
    }
    const [x, y] = list(place, `point ${key}`);
    landmarks[index] = { x: number(x, `point ${key}`), y: number(y, `point ${key}`) };
  }
  return {
    t: number(frame.t, "frame.t"),
    landmarks,
    shapes: Object.entries(object(frame.shapes, "frame.shapes")).map(
      ([categoryName, score]): Blendshape => ({ categoryName, score: number(score, categoryName) }),
    ),
    luma: number(frame.luma, "frame.luma"),
  };
}

function parseLook(value: unknown): TrueLook {
  const look = object(value, "look");
  const start = number(look.start, "look.start");
  const end = number(look.end, "look.end");
  if (end < start) throw new Error("a look ends before it starts");
  return { start, end, at: { x: number(look.x, "look.x"), y: number(look.y, "look.y") } };
}

export function parseGazeRecordings(json: unknown): GazeCase[] {
  const file = object(json, "the recordings file");
  if (file.version !== 1) throw new Error("unsupported recordings version");
  return list(file.recordings, "recordings").map((entry) => {
    const recording = object(entry, "recording");
    const id = text(recording.id, "recording id");
    text(recording.consent, `${id}: consent`);
    text(recording.source, `${id}: source`);
    const tags = list(recording.tags, `${id}: tags`).map((tag) => text(tag, `${id}: tag`));
    const clicks = list(recording.clicks, `${id}: clicks`).map((t) => number(t, `${id}: click`));
    if (clicks.length !== 0 && clicks.length !== 5) {
      throw new Error(`${id}: the eye check has five clicks, or none when it was skipped`);
    }
    return {
      id,
      profile: tags.length === 0 ? "recorded" : tags.join(", "),
      screen: parseScreen(recording.screen),
      check:
        clicks.length === 0
          ? null
          : { clicks, frames: list(recording.check, `${id}: check`).map(parseFrame) },
      frames: list(recording.frames, `${id}: frames`).map(parseFrame),
      looks: list(recording.looks, `${id}: looks`).map(parseLook),
    };
  });
}
