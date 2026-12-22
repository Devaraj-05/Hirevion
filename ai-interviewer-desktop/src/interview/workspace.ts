/**
 * How the interview screen is laid out (C8-14, owner 2026-12-02: "the coding panel only at the time
 * of the coding"): the question and both voices while talking; for a coding question, the code area
 * under the question, with both voices still below it. Every other answer is only spoken (ADR-0104).
 */
export type Layout = "talk" | "code";

export function layoutOf(question: { workspace?: string } | null | undefined): Layout {
  return question?.workspace === "code" ? "code" : "talk";
}
