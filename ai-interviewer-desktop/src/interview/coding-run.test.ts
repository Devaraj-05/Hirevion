import { describe, expect, it } from "vitest";
import en from "../i18n/en-IN.json";
import us from "../i18n/en-US.json";
import type { CodeExampleResult, CodeRun } from "../native/commands";
import { resultOf, runOutcome } from "./coding-run";

function example(changes: Partial<CodeExampleResult> = {}): CodeExampleResult {
  return {
    name: "The example",
    args: "[[1, 2]]",
    expected: "3",
    status: "passed",
    got: "3",
    error: "",
    ...changes,
  };
}
const run = (changes: Partial<CodeRun>): CodeRun => ({
  status: "ran",
  error: "",
  printed: "",
  examples: [example()],
  ...changes,
});

describe("running the examples", () => {
  it("counts what passed", () => {
    expect(runOutcome(run({}))).toEqual({ kind: "all", total: 1 });
    const mixed = run({ examples: [example(), example({ status: "wrong", got: "4" })] });
    expect(runOutcome(mixed)).toEqual({ kind: "some", passed: 1, total: 2 });
  });

  it("tells code that doesn't start from a runner that is away", () => {
    expect(runOutcome(run({ status: "compile_error", examples: [] }))).toEqual({
      kind: "stopped",
    });
    expect(runOutcome(run({ status: "not_run", examples: [] }))).toEqual({ kind: "away" });
  });

  it("shows a result, an error's words, or why there is neither", () => {
    expect(resultOf(example({ status: "wrong", got: "4" }))).toEqual({ text: "4" });
    expect(resultOf(example({ status: "error", got: "", error: "KeyError: 1" }))).toEqual({
      text: "KeyError: 1",
    });
    expect(resultOf(example({ status: "timeout", got: "" }))).toEqual({ why: "timeout" });
  });

  it("has a sentence for every way a test can stop, in both languages", () => {
    for (const messages of [en, us]) {
      const why = messages.coding.run.why;
      expect(Object.keys(why).sort()).toEqual(
        ["crashed", "memory", "not_reached", "output", "timeout"].sort(),
      );
    }
  });
});
