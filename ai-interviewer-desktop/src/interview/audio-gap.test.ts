import { describe, expect, it } from "vitest";
import { AudioGapWatch } from "./audio-gap";

/** The interviewer speaks from 0 s: 50 packets a second, read every half second. */
function speaking(watch: AudioGapWatch, fromMs: number, toMs: number, start = fromMs / 20) {
  const gaps: number[] = [];
  let packets = start;
  for (let at = fromMs; at <= toMs; at += 500) {
    const gap = watch.look(at, packets, true);
    if (gap !== null) gaps.push(gap);
    packets += 25;
  }
  return { gaps, packets };
}

describe("AudioGapWatch", () => {
  it("says nothing while the voice arrives", () => {
    const watch = new AudioGapWatch();
    expect(speaking(watch, 0, 10_000).gaps).toEqual([]);
    expect(watch.stalled(10_000)).toBe(false);
  });

  it("reports a silence in the middle of a sentence once, when the voice is back", () => {
    const watch = new AudioGapWatch();
    const { packets } = speaking(watch, 0, 4_000);
    const stopped = packets - 25;
    for (const at of [4_500, 5_000, 5_500, 6_000, 6_500]) {
      expect(watch.look(at, stopped, true)).toBeNull();
    }
    expect(watch.stalled(6_500)).toBe(true);
    expect(watch.look(7_000, stopped + 25, true)).toBe(3);
    expect(watch.look(7_500, stopped + 50, true)).toBeNull();
    expect(watch.stalled(7_500)).toBe(false);
  });

  it("reports the missed end of a turn when no more sound comes", () => {
    const watch = new AudioGapWatch();
    const { packets } = speaking(watch, 0, 4_000);
    watch.look(5_000, packets - 25, true);
    expect(watch.look(6_500, packets - 25, false)).toBe(2.5);
    expect(watch.look(7_000, packets - 25, false)).toBeNull();
  });

  it("ignores a hiccup, and the quiet before the first word", () => {
    const watch = new AudioGapWatch();
    // The state says "speaking" before the voice is made.
    for (const at of [0, 1_000, 2_000, 3_000]) expect(watch.look(at, 10, true)).toBeNull();
    expect(watch.look(4_000, 40, true)).toBeNull();
    expect(watch.look(5_000, 40, true)).toBeNull();
    expect(watch.look(5_300, 60, true)).toBeNull();
  });

  it("ignores silence while the candidate answers", () => {
    const watch = new AudioGapWatch();
    speaking(watch, 0, 2_000);
    for (let at = 2_500; at < 60_000; at += 500) expect(watch.look(at, 100, false)).toBeNull();
    expect(watch.stalled(60_000)).toBe(false);
    expect(watch.look(60_000, 130, true)).toBeNull();
  });

  it("counts a reconnect as one gap, from when the sound stopped", () => {
    const watch = new AudioGapWatch();
    const { packets } = speaking(watch, 0, 4_000);
    watch.look(4_500, packets - 25, true);
    watch.reconnecting(6_000);
    watch.reconnecting(6_500);
    expect(watch.look(7_000, packets - 25, true)).toBeNull();
    expect(watch.stalled(7_000)).toBe(true);
    // The voice came back under the same reconnect: still one gap.
    expect(watch.look(8_500, packets, true)).toBeNull();
    expect(watch.reconnected(9_000)).toBe(5);
    expect(watch.look(9_500, packets + 25, true)).toBeNull();
  });

  it("counts a reconnect while the candidate speaks, and not one of a moment", () => {
    const watch = new AudioGapWatch();
    watch.reconnecting(1_000);
    expect(watch.reconnected(6_200)).toBe(5.2);
    watch.reconnecting(7_000);
    expect(watch.reconnected(7_300)).toBeNull();
    expect(watch.reconnected(8_000)).toBeNull();
  });
});
