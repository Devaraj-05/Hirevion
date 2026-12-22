import { describe, expect, it } from "vitest";
import { DEFAULT_VISION_CONFIG } from "../config";
import { phoneEpisodes, replayPhones } from "./phone-eval";

const SHIPPED = {
  score: DEFAULT_VISION_CONFIG.phoneMinScore,
  holdMs: DEFAULT_VISION_CONFIG.signals.PHONE_DETECTED.critical_after_ms ?? 0,
};
const seen = (looks: number[], setting = SHIPPED) =>
  phoneEpisodes({ id: "x", looks }, setting, DEFAULT_VISION_CONFIG);

describe("replaying phone scores through the desktop's rules (C9)", () => {
  it("reports a phone that stays, from its first look", async () => {
    const [episode, ...more] = await seen([0, 0, 0.8, 0.8, 0.8, 0.8, 0.8, 0, 0, 0]);
    expect(more).toEqual([]);
    expect(episode?.[0]).toBeGreaterThanOrEqual(2);
    expect(episode?.[0]).toBeLessThan(3);
    expect(episode?.[1]).toBeGreaterThan(6);
    expect(episode?.[1]).toBeLessThan(9);
  });

  it("runs to the end of the video when the phone is still there", async () => {
    expect((await seen([0.8, 0.8, 0.8, 0.8, 0.8]))[0]?.[1]).toBeCloseTo(4.8);
  });

  it("reports nothing for a glimpse, or for a score under the setting's", async () => {
    expect(await seen([0, 0.9, 0, 0, 0, 0.9, 0, 0])).toEqual([]);
    const unsure = Array.from({ length: 10 }, () => 0.45);
    expect(await seen(unsure)).toEqual([]);
    expect(await seen(unsure, { score: 0.4, holdMs: 2_000 })).toHaveLength(1);
  });

  it("answers for every video and setting", async () => {
    const clips = [
      { id: "phone", looks: [0.7, 0.7, 0.7, 0.7, 0.7, 0.7] },
      { id: "none", looks: [0, 0, 0, 0, 0, 0] },
    ];
    const settings = [
      { score: 0.5, holdMs: 2_000 },
      { score: 0.8, holdMs: 2_000 },
    ];
    const all = await replayPhones(clips, settings, DEFAULT_VISION_CONFIG);
    expect(all.phone?.map((found) => found.length)).toEqual([1, 0]);
    expect(all.none?.map((found) => found.length)).toEqual([0, 0]);
  });
});
