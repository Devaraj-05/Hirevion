import type { CodeExampleResult, CodeRun } from "../native/commands";

/**
 * Running the question's examples (ADR-0141): which sentence says how it went. The words are
 * the i18n keys under `coding.run`. A run that couldn't be made says so and never sounds like the
 * candidate's fault: they can go on and submit.
 */
export type RunOutcome =
  | { kind: "all"; total: number }
  | { kind: "some"; passed: number; total: number }
  | { kind: "stopped" }
  | { kind: "away" };

export function runOutcome(run: CodeRun): RunOutcome {
  if (run.status === "not_run") return { kind: "away" };
  if (run.status === "compile_error" || run.examples.length === 0) return { kind: "stopped" };
  const passed = run.examples.filter((one) => one.status === "passed").length;
  const total = run.examples.length;
  return passed === total ? { kind: "all", total } : { kind: "some", passed, total };
}

/** What an example gave, when there is a result to show; else which sentence says why not. */
export function resultOf(one: CodeExampleResult): { text: string } | { why: string } {
  if (one.status === "passed" || one.status === "wrong") return { text: one.got };
  if (one.status === "error") return { text: one.error };
  return { why: one.status };
}
