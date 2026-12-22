import type { Blendshape, Point } from "../gaze";
import type { GazeFrame, Screen, Spot, TrueLook } from "./gaze-eval";
import { RECORDED_POINTS } from "./gaze-recordings";

/**
 * What a volunteer is asked to look at while their eye movement is recorded (`recorder.html`), and
 * the file that is saved: six face points and the eye blendshapes per frame, never a picture.
 */

/** The time between seeing where to look and looking there; frames in it say nothing certain. */
export const SETTLE_MS = 800;
export const LOOK_MS = 4_000;
/** Longer than the 10 s after which a look away is reported. */
export const AWAY_MS = 14_000;
const LOOKS_BETWEEN = 6;

export interface Target {
  at: Spot;
  forMs: number;
  /** The paper mark to look at when it isn't on the screen. */
  mark: "left" | "right" | "below" | null;
}

/** Where the three paper marks go, in cm from the edge of the picture. */
export const MARK_CM = 20;

function away(mark: "left" | "right" | "below", screen: Screen): Spot {
  if (mark === "left") return { x: -MARK_CM / screen.widthCm, y: 0.5 };
  if (mark === "right") return { x: 1 + MARK_CM / screen.widthCm, y: 0.5 };
  return { x: 0.5, y: 1 + MARK_CM / screen.heightCm };
}

/** Spots all over the screen, with a long look at each paper mark in between. */
export function targets(screen: Screen, random: () => number): Target[] {
  const plan: Target[] = [];
  const onScreen = () => {
    for (let look = 0; look < LOOKS_BETWEEN; look++) {
      const at = { x: 0.04 + 0.92 * random(), y: 0.04 + 0.92 * random() };
      plan.push({ at, forMs: LOOK_MS, mark: null });
    }
  };
  onScreen();
  for (const mark of ["left", "below", "right"] as const) {
    plan.push({ at: away(mark, screen), forMs: AWAY_MS, mark });
    onScreen();
  }
  return plan;
}

/** The look a target asks for, once the eyes had time to get there. */
export function trueLook(target: Target, shownAt: number): TrueLook {
  return { start: shownAt + SETTLE_MS, end: shownAt + target.forMs, at: target.at };
}

/** One frame as the file keeps it: only the points and shapes `gaze.ts` reads. */
export function recordedFrame(
  t: number,
  landmarks: readonly Point[],
  shapes: readonly Blendshape[],
  luma: number,
) {
  const short = (value: number) => Math.round(value * 1e5) / 1e5;
  const points: Record<string, [number, number]> = {};
  for (const index of RECORDED_POINTS) {
    const point = landmarks[index];
    if (point) points[index] = [short(point.x), short(point.y)];
  }
  const eyes = shapes.filter((shape) => /^eye(Look|Blink)/.test(shape.categoryName));
  return {
    t: Math.round(t),
    points,
    shapes: Object.fromEntries(eyes.map((shape) => [shape.categoryName, short(shape.score)])),
    luma: short(luma),
  };
}

export type RecordedFrame = ReturnType<typeof recordedFrame>;

export interface About {
  id: string;
  tags: string[];
  consent: string;
  source: string;
  screen: Screen;
}

/** The file `hv eval-gaze --recordings` reads. */
export function recordingFile(
  about: About,
  check: { clicks: readonly number[]; frames: readonly RecordedFrame[] },
  frames: readonly RecordedFrame[],
  looks: readonly TrueLook[],
) {
  return {
    version: 1,
    recordings: [
      {
        id: about.id,
        tags: about.tags,
        consent: about.consent,
        source: about.source,
        screen: {
          width_cm: about.screen.widthCm,
          height_cm: about.screen.heightCm,
          distance_cm: about.screen.distanceCm,
          camera_above_cm: about.screen.cameraAboveCm,
        },
        clicks: check.clicks,
        check: check.frames,
        frames,
        looks: looks.map(({ start, end, at }) => ({ start, end, x: at.x, y: at.y })),
      },
    ],
  };
}

/** For the tests: a generated frame in the file's form. */
export const asRecorded = (frame: GazeFrame): RecordedFrame =>
  recordedFrame(frame.t, frame.landmarks, frame.shapes, frame.luma);
