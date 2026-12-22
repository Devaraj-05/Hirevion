import { readFileSync, writeFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { measureAll } from "../src/vision/eval/gaze-eval";
import { people } from "../src/vision/eval/gaze-people";
import { parseGazeRecordings } from "../src/vision/eval/gaze-recordings";

/**
 * The full measurement behind `hv eval-gaze`: generated people for 45 minutes each, or the
 * recordings in `HV_GAZE_INPUT`, written as JSON to `HV_GAZE_REPORT`. It runs in Vitest because
 * it measures the app's own TypeScript, and is skipped in the normal test run, which measures a
 * smaller set in `src/vision/eval/gaze-eval.test.ts`.
 */
const out = process.env.HV_GAZE_REPORT;
const input = process.env.HV_GAZE_INPUT;

describe.skipIf(!out)("the gaze measurement", () => {
  it("measures every person and writes the report", { timeout: 1_200_000 }, () => {
    const cases = input
      ? parseGazeRecordings(JSON.parse(readFileSync(input, "utf8")))
      : people({ each: Number(process.env.HV_GAZE_PEOPLE ?? 5) });
    const report = measureAll(cases);
    expect(report.people).toBeGreaterThan(0);
    writeFileSync(out, JSON.stringify(report, null, 2));
  });
});
