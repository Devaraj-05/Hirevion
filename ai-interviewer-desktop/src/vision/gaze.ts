/**
 * Where the candidate looks (SP-15b, PRD §57): frame → face → landmarks → eyes → gaze → temporal
 * smoothing → event. MediaPipe's face landmarker gives 478 landmarks and ARKit-style eye
 * blendshapes; this turns them into four numbers. Only the numbers leave the worker, never the
 * landmarks; `calibration.ts` turns them into a direction, against this candidate's own eye check
 * and never without one (C9, ADR-0112). Gaze is a signal, never proof (§57): it is information
 * until it lasts, a warning after 10 s, and never critical on its own (the server's rules).
 */

/** Head turn and eye direction from one frame. */
export interface GazeReading {
  /** The nose's place between the cheeks, -0.5 to 0.5: positive is the candidate's left. */
  yaw: number;
  /** The nose's place from the eye line to the chin, 0 to 1: larger is the head bent down. */
  pitch: number;
  /** Eyes' horizontal look, -1 to 1: positive is the candidate's left. */
  eyeX: number;
  /** Eyes' vertical look, -1 to 1: positive is down. */
  eyeY: number;
}

/** Where the candidate looks; up joined the others on 2026-12-04 (C8-20: "looking up or away"). */
export type GazeDirection = "center" | "left" | "right" | "down" | "up";

export interface Point {
  x: number;
  y: number;
}

export interface Blendshape {
  categoryName: string;
  score: number;
}

// MediaPipe face mesh indices: nose tip, the cheeks (the picture's left and right), the outer eye
// corners, the chin.
const NOSE = 1;
const CHEEK_A = 234;
const CHEEK_B = 454;
const EYE_A = 33;
const EYE_B = 263;
const CHIN = 152;

/** Two eyes that look this differently can't be read as one direction: a squint, an eye that
 * doesn't move, or a reflection on one lens of a pair of glasses. */
export const EYES_APART = 0.45;
/** One eye this much more closed than the other: covered, or an eye the candidate doesn't use. */
export const ONE_EYE_CLOSED = 0.5;
/** Both eyes this closed is a blink or closed eyes, not a look. */
export const EYES_CLOSED = 0.8;

function score(shapes: readonly Blendshape[], name: string): number {
  return shapes.find((shape) => shape.categoryName === name)?.score ?? 0;
}

/**
 * The reading for one face, or null when it can't be read: its landmarks are missing or
 * degenerate, an eye is closed or covered, or the eyes don't agree. Null is "not measured", never
 * "looking away".
 */
export function readingFromLandmarks(
  landmarks: readonly Point[],
  blendshapes: readonly Blendshape[],
): GazeReading | null {
  const nose = landmarks[NOSE];
  const a = landmarks[CHEEK_A];
  const b = landmarks[CHEEK_B];
  const eyeA = landmarks[EYE_A];
  const eyeB = landmarks[EYE_B];
  const chin = landmarks[CHIN];
  if (!nose || !a || !b || !eyeA || !eyeB || !chin) return null;
  const width = b.x - a.x;
  const eyeLine = (eyeA.y + eyeB.y) / 2;
  const height = chin.y - eyeLine;
  if (Math.abs(width) < 1e-3 || height < 1e-3) return null;
  const blinkLeft = score(blendshapes, "eyeBlinkLeft");
  const blinkRight = score(blendshapes, "eyeBlinkRight");
  if (Math.abs(blinkLeft - blinkRight) > ONE_EYE_CLOSED) return null;
  if (Math.min(blinkLeft, blinkRight) > EYES_CLOSED) return null;
  const leftEye = score(blendshapes, "eyeLookOutLeft") - score(blendshapes, "eyeLookInLeft");
  const rightEye = score(blendshapes, "eyeLookInRight") - score(blendshapes, "eyeLookOutRight");
  if (Math.abs(leftEye - rightEye) > EYES_APART) return null;
  const down = score(blendshapes, "eyeLookDownLeft") + score(blendshapes, "eyeLookDownRight");
  const up = score(blendshapes, "eyeLookUpLeft") + score(blendshapes, "eyeLookUpRight");
  return {
    yaw: (nose.x - a.x) / width - 0.5,
    pitch: (nose.y - eyeLine) / height,
    eyeX: (leftEye + rightEye) / 2,
    eyeY: (down - up) / 2,
  };
}
