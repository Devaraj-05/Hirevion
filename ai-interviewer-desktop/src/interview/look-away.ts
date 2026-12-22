import type { GazeDirection } from "../vision/gaze";

/**
 * The candidate's own warning when they look away or leave the camera's view (C8-16, owner
 * 2026-12-02: "give him a warning like dont look away from the screen"). It shows after
 * 10 s, when the server's own rule notes a warning event (PRD §57; never critical on its own), and
 * hides when they look back; the same words come at most once every 30 s. Until C8-43 it came after
 * 3 s, which told off candidates who only looked up to think.
 */
export const LOOK_AWAY_MS = 10_000;
export const NUDGE_EVERY_MS = 30_000;

export type Look = "ok" | "away" | "no_face";
/** The nudge's words are the desktop's `vision.nudges.<kind>`. */
export type LookNudge = "GAZE_DEVIATION" | "FACE_ABSENT";

const NUDGE: Record<Exclude<Look, "ok">, LookNudge> = {
  away: "GAZE_DEVIATION",
  no_face: "FACE_ABSENT",
};

/** One frame's look: no face, one face looking away, or fine (two faces aren't a look-away). */
export function lookOf(faces: number, gaze: GazeDirection | null | undefined): Look {
  if (faces === 0) return "no_face";
  if (faces === 1 && gaze && gaze !== "center") return "away";
  return "ok";
}

export class LookAway {
  private look: Look = "ok";
  private since = 0;
  private showing: LookNudge | null = null;
  private readonly last = new Map<LookNudge, number>();

  /** The nudge to show after this frame, or null. */
  update(t: number, look: Look): LookNudge | null {
    if (look !== this.look) {
      this.look = look;
      this.since = t;
      this.showing = null;
    }
    if (look === "ok" || this.showing) return this.showing;
    const kind = NUDGE[look];
    const said = this.last.get(kind);
    if (t - this.since >= LOOK_AWAY_MS && (said === undefined || t - said >= NUDGE_EVERY_MS)) {
      this.showing = kind;
      this.last.set(kind, t);
    }
    return this.showing;
  }
}
