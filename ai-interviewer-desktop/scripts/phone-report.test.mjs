import { readFileSync, writeFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { DEFAULT_VISION_CONFIG } from "../src/vision/config";
import { replayPhones } from "../src/vision/eval/phone-eval";

/**
 * The desktop's half of `hv eval-vision`: the detector's scores in `HV_PHONE_LOOKS` go through
 * the app's own phone check and rules, and the episodes they give are written to
 * `HV_PHONE_REPORT`. It runs in Vitest because it measures the app's own TypeScript; without
 * those two it is skipped (`src/vision/eval/phone-eval.test.ts` tests the replay itself).
 */
const looks = process.env.HV_PHONE_LOOKS;
const out = process.env.HV_PHONE_REPORT;

describe.skipIf(!looks || !out)("the phone measurement", () => {
  it("replays every video and writes the episodes", { timeout: 1_200_000 }, async () => {
    const { clips, settings } = JSON.parse(readFileSync(looks, "utf8"));
    const shipped = {
      possible: {
        score: DEFAULT_VISION_CONFIG.phoneMinScore,
        holdMs: DEFAULT_VISION_CONFIG.signals.PHONE_DETECTED.critical_after_ms,
      },
      sure: DEFAULT_VISION_CONFIG.phoneSure,
    };
    const episodes = await replayPhones(clips, settings, DEFAULT_VISION_CONFIG);
    expect(Object.keys(episodes)).toHaveLength(clips.length);
    writeFileSync(out, JSON.stringify({ shipped, episodes }));
  });
});
