import { assessFace, type FaceIssue } from "../checks/face";
import type { FaceObservation } from "../vision/types";

/**
 * Whether a photo is good enough for a person to compare (ADR-0162), measured on the candidate's
 * computer before it is sent: light, sharpness, glare and whether one face is in it. It never
 * says whose face it is.
 *
 * The limits are starting values. A photo that misses them can still be sent after a few tries:
 * a camera, a skin tone or a head covering that the measures don't suit must not keep anyone
 * from their interview, and a person looks at the photo anyway.
 */

export interface Measures {
  /** Mean light, 0 (black) to 1 (white). */
  brightness: number;
  /** How much fine detail there is: the variance of the Laplacian on a 640-pixel copy. */
  sharpness: number;
  /** The share of the picture that is burnt out to white, as a lamp's reflection on a card is. */
  glare: number;
  /** Faces seen; null when they couldn't be looked for. */
  faces: number | null;
}

export type PhotoIssue = FaceIssue | "blurred" | "too_bright" | "glare";

export const LIMITS = {
  darkBelow: 0.22,
  brightAbove: 0.88,
  /** A face has soft parts; print has hard edges. */
  faceSharpness: 15,
  documentSharpness: 45,
  glareShare: 0.04,
} as const;

/** After this many photos of one kind the candidate may send one the checks aren't happy with. */
export const TRIES_BEFORE_ANYWAY = 2;

/** Issues that mean the photo doesn't show what it must; the rest is advice. */
const HOLDING: readonly PhotoIssue[] = ["no_face", "multiple_faces", "obstructed", "blurred"];

/** Measures RGBA pixels (canvas `ImageData`), scaled to about 640 pixels wide by the caller. */
export function measure(
  pixels: { data: Uint8ClampedArray | Uint8Array; width: number; height: number },
  faces: number | null = null,
): Measures {
  const { data, width, height } = pixels;
  const count = width * height;
  if (count === 0) return { brightness: 0, sharpness: 0, glare: 0, faces };
  const luma = new Float32Array(count);
  let sum = 0;
  let burnt = 0;
  for (let i = 0; i < count; i += 1) {
    const at = i * 4;
    const value =
      0.299 * (data[at] ?? 0) + 0.587 * (data[at + 1] ?? 0) + 0.114 * (data[at + 2] ?? 0);
    luma[i] = value;
    sum += value;
    if (value >= 250) burnt += 1;
  }
  let edges = 0;
  let squares = 0;
  let inner = 0;
  for (let y = 1; y < height - 1; y += 1) {
    for (let x = 1; x < width - 1; x += 1) {
      const i = y * width + x;
      const value =
        4 * (luma[i] ?? 0) -
        (luma[i - 1] ?? 0) -
        (luma[i + 1] ?? 0) -
        (luma[i - width] ?? 0) -
        (luma[i + width] ?? 0);
      edges += value;
      squares += value * value;
      inner += 1;
    }
  }
  const mean = inner ? edges / inner : 0;
  return {
    brightness: sum / count / 255,
    sharpness: inner ? squares / inner - mean * mean : 0,
    glare: burnt / count,
    faces,
  };
}

/** What to tell the candidate about a photo of themselves, most important first. */
export function faceIssues(measures: Measures, watched: readonly FaceObservation[]): PhotoIssue[] {
  const found = new Set<PhotoIssue>(
    assessFace(watched).issues.filter((issue) => issue !== "unavailable"),
  );
  if (measures.brightness < LIMITS.darkBelow) found.add("too_dark");
  if (measures.brightness > LIMITS.brightAbove) found.add("too_bright");
  // A dark picture is always soft: more light is the thing to say.
  if (measures.sharpness < LIMITS.faceSharpness && !found.has("too_dark")) found.add("blurred");
  return [...found];
}

/** What to tell the candidate about a photo of their ID. */
export function documentIssues(measures: Measures): PhotoIssue[] {
  if (measures.brightness < LIMITS.darkBelow) return ["too_dark"];
  const found: PhotoIssue[] = [];
  if (measures.sharpness < LIMITS.documentSharpness) found.push("blurred");
  if (measures.glare > LIMITS.glareShare) found.push("glare");
  if (measures.brightness > LIMITS.brightAbove) found.push("too_bright");
  return found;
}

/** Whether "Use this photo" is offered: at once for a good one, and after a few tries for any. */
export function mayUse(issues: readonly PhotoIssue[], tries: number): boolean {
  return tries > TRIES_BEFORE_ANYWAY || !issues.some((issue) => HOLDING.includes(issue));
}
