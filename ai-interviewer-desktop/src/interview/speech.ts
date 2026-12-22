import type { VoiceState } from "../native/commands";

/** The interview's voice connection, as the screen shows it. */
export type Connection = "connecting" | "connected" | "reconnecting" | "off";

/** Who has the floor (C8-12, ADR-0104): said in words beside each speaker's name, and whose level
 * meter moves. */
export type Speech =
  | "speaking"
  | "listening"
  | "candidate"
  | "thinking"
  | "connecting"
  | "reconnecting"
  | "off"
  /** Waiting for submitted code, paused or ended. */
  | "resting";

export function speechOf(
  voice: VoiceState,
  connection: Connection,
  candidateSpeaking: boolean,
): Speech {
  if (connection === "off") return "off";
  if (connection === "reconnecting") return "reconnecting";
  if (connection !== "connected") return "connecting";
  if (voice === "speaking") return "speaking";
  if (voice === "thinking") return "thinking";
  if (voice === "listening") return candidateSpeaking ? "candidate" : "listening";
  return candidateSpeaking ? "candidate" : "resting";
}

export type InterviewerWord =
  | "speaking"
  | "listening"
  | "thinking"
  | "connecting"
  | "reconnecting"
  | "waiting"
  | "waitingForCode";
export type CandidateWord = "speaking" | "turn" | "ready" | "wait";

/**
 * The word beside each name. The candidate's own row tells them when it is their turn: a nervous
 * candidate shouldn't have to work that out from the interviewer's silence. While they write code
 * the interviewer waits, and they may talk whenever they like.
 */
export function speechWords(
  speech: Speech,
  coding: boolean,
): { interviewer: InterviewerWord; candidate: CandidateWord } {
  switch (speech) {
    case "speaking":
    case "thinking":
      return { interviewer: speech, candidate: "ready" };
    case "listening":
      return { interviewer: "listening", candidate: "turn" };
    case "candidate":
      return { interviewer: "listening", candidate: "speaking" };
    case "resting":
      return { interviewer: coding ? "waitingForCode" : "waiting", candidate: "ready" };
    case "reconnecting":
      return { interviewer: "reconnecting", candidate: "wait" };
    default:
      return { interviewer: "connecting", candidate: "wait" };
  }
}
