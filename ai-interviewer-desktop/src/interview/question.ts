import type { Question } from "../native/commands";

/**
 * What the question's place on the interview screen says (C8-42, owner 2026-12-18): the current
 * question in full, never cut, until the next one replaces it. The captions only carry the latest
 * words, so a long turn (an acknowledgement, a transition, then the question) used to lose the
 * question itself.
 */
export type QuestionLine =
  | { kind: "question"; id: string; number: number; text: string }
  /** Before the first question. */
  | { kind: "starting" };

/**
 * `last` is the last question shown. The server clears the question once it's answered, so the
 * last one stays pinned through the interviewer's reply and goodbye. The server counts questions
 * from 0.
 */
export function questionLine(question: Question | null, last: Question | null): QuestionLine {
  const shown = question?.text.trim() ? question : last;
  if (!shown) return { kind: "starting" };
  return { kind: "question", id: shown.id, number: shown.index + 1, text: shown.text };
}

/** How large a question is set: a short one fills its place, a long one still fits it. */
export function questionSize(text: string): "short" | "medium" | "long" {
  return text.length <= 120 ? "short" : text.length <= 320 ? "medium" : "long";
}
