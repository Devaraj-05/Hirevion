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
  /** Why it failed: the centre wasn't looked at, the corners weren't, some points were accepted
   * without a clear reading, no reading could be taken (the camera or face tracking didn't
   * start), or the candidate skipped it (ADR-0104). */
  reason?: "not_centred" | "corners_too_close" | "unclear_points" | "unavailable" | "skipped";
  /** The points (1 to 5) accepted without a clear reading. */
  unclear?: number[];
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
      // Without storage the check isn't kept: the interview judges gaze as before.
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
 * (`startedAt`, server time); the server sets its severity (INFO or WARNING). */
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
      ...(check.unclear ? { unclear_points: check.unclear } : {}),
      corners: check.corners,
      centre: check.centre,
      taken_at: check.at,
    },
  };
}
