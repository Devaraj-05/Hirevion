import type { Connection } from "./orb-state";

/**
 * The interview screen's left column (C8-12): empty until a question needs somewhere to work. A
 * coding question opens its console (ADR-0033), a design question its notes pad (ADR-0041).
 */
export type Workspace = "code" | "notes" | null;

export function workspaceOf(question: { workspace?: string } | null | undefined): Workspace {
  if (question?.workspace === "code") return "code";
  if (question?.workspace === "whiteboard") return "notes";
  return null;
}

/**
 * How the interview screen is laid out (C8-14, owner 2026-12-02: "the coding panel only at the
 * time of the coding"): the interviewer and the cameras while talking; the notes pad beside them
 * for a design question (answered by voice); and for a coding question the console takes the
 * interviewer's place, since the AI only reads it and then waits for Submit.
 */
export type Layout = "talk" | "notes" | "code";

export function layoutOf(workspace: Workspace): Layout {
  return workspace ?? "talk";
}

/** Typed answers only where speech can't be used; a coding question is answered in its console. */
export function typedAnswers(
  answerMode: string | undefined,
  connection: Connection,
  workspace: Workspace,
): boolean {
  return (answerMode === "text" || connection === "off") && workspace !== "code";
}
