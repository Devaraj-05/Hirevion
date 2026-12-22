import type { LiveThirdEye } from "../third-eye/pairing";

/** How one part that protects the interview is doing. */
export type Health = "starting" | "ok" | "problem";

/** PRD §32's status strip: the camera, face tracking, the microphone, the screen and the phone. */
export interface Indicators {
  camera: Health;
  /** The on-device face module (C8-15: its own item; the camera can be fine while it isn't). */
  face: Health;
  microphone: Health;
  screen: Health;
  /** Null when there's no phone to watch: none used, or none paired. */
  phone: Health | null;
}

/** The interview services' parts, as `InterviewServices` reports their problems. */
export type ServicePart = "recording" | "vision" | "proctoring";

/** PRD §32's status strip, from what the services and the phone's watcher report. */
export function indicators(
  problems: Set<ServicePart> | null,
  phone: LiveThirdEye | null,
): Indicators {
  const health = (...parts: ServicePart[]): Health =>
    parts.some((part) => problems?.has(part)) ? "problem" : problems ? "ok" : "starting";
  const watched = phone !== null && phone !== "not_required" && phone !== "not_paired";
  return {
    camera: health("recording"),
    face: health("vision"),
    microphone: health("recording"),
    screen: health("proctoring", "recording"),
    phone: watched
      ? phone === "connected"
        ? "ok"
        : phone === "connecting"
          ? "starting"
          : "problem"
      : null,
  };
}

/** What the side camera's tile says when it has no picture (C8-15: it matches the state; the
 * run of 2026-12-02 said "Connecting to your phone" with no phone paired). */
export type PhoneNote = "connecting" | "noPicture" | "lost" | "notPaired";

export function phoneNote(phone: LiveThirdEye | null): PhoneNote {
  switch (phone) {
    case null:
    case "connecting":
      return "connecting";
    case "connected":
      return "noPicture";
    case "disconnected":
      return "lost";
    default:
      return "notPaired";
  }
}

/** What can go wrong during the interview, as the candidate reads it. */
export type ProblemKey = "voice" | "phone" | "recording" | "checks" | "face";

/** The open problems, the ones the candidate can act on first (ADR-0104): said in words in the
 * top bar and under it. */
export function problemsOf(
  parts: Set<ServicePart> | null,
  { phoneLost, voiceFailed }: { phoneLost: boolean; voiceFailed: boolean },
): ProblemKey[] {
  const open: [ProblemKey, boolean | undefined][] = [
    ["voice", voiceFailed],
    ["phone", phoneLost],
    ["recording", parts?.has("recording")],
    ["checks", parts?.has("proctoring")],
    ["face", parts?.has("vision")],
  ];
  return open.filter(([, wrong]) => wrong).map(([key]) => key);
}
