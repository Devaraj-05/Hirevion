import type { Calibration, Targets } from "../vision/calibration";
import type { GazeReading } from "../vision/gaze";
import type { ProctoringEventDraft } from "../vision/types";

/**
 * The eye check's result (C8-16), kept on this computer for its interview: the interview screen
 * judges gaze against it and sends it once as a proctoring event, and a reconnect (C8-9) finds it
 * again. Numbers only: five readings and the verdict, never a picture.
 */
export interface EyeCheck {
  verdict: "passed" | "failed";
  /** Why it failed: the centre wasn't looked at, the corners weren't, no reading could be
   * taken (the camera or face tracking didn't start), a point couldn't be read after two tries,
   * or the candidate skipped it (C8-42). */
  reason?: "not_centred" | "corners_too_close" | "unavailable" | "unclear" | "skipped";
  corners: Targets | null;
  centre: GazeReading | null;
  /** When it was taken (server time). */
  at: string;
}

export interface StoredEyeCheck extends EyeCheck {
  sent: boolean;
}

const KEY = "hv:eye-check:";

export function eyeCheckStore(storage: Storage | null) {
  const read = (interviewId: string): StoredEyeCheck | null => {
    try {
      const raw = storage?.getItem(KEY + interviewId);
      const value = raw ? (JSON.parse(raw) as StoredEyeCheck) : null;
      return value && (value.verdict === "passed" || value.verdict === "failed") ? value : null;
    } catch {
      return null;
    }
  };
  const write = (interviewId: string, value: StoredEyeCheck) => {
    try {
      storage?.setItem(KEY + interviewId, JSON.stringify(value));
    } catch {
      // Without storage the check is not kept: where the candidate looks is then not measured.
    }
  };
  return {
    load: read,
    save: (interviewId: string, check: EyeCheck) => write(interviewId, { ...check, sent: false }),
    markSent: (interviewId: string) => {
      const found = read(interviewId);
      if (found) write(interviewId, { ...found, sent: true });
    },
  };
}

/** The app's store, in the webview's local storage. */
export const eyeChecks = eyeCheckStore(
  (() => {
    try {
      return globalThis.localStorage ?? null;
    } catch {
      return null;
    }
  })(),
);

/** The calibration the interview uses: only a passed check defines "looking at the screen". */
export function calibrationOf(check: EyeCheck | null): Calibration | null {
  return check?.verdict === "passed" && check.corners && check.centre
    ? { corners: check.corners, centre: check.centre }
    : null;
}

/** The eye check as a proctoring event, sent once the interview's proctoring session is open
 * (`startedAt`, server time). Information only, passed or not (C9). */
export function eyeCheckEvent(check: EyeCheck, startedAt: string): ProctoringEventDraft {
  return {
    event: check.verdict === "passed" ? "GAZE_CALIBRATED" : "GAZE_CALIBRATION_FAILED",
    source: "camera",
    started_at: startedAt,
    duration_ms: 0,
    confidence: 1,
    evidence: [],
    details: {
      reason: check.reason ?? null,
      corners: check.corners,
      centre: check.centre,
      taken_at: check.at,
    },
  };
}
