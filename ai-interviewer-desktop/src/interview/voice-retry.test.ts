import { describe, expect, it } from "vitest";
import { interviewOver, retryDelay } from "./voice-retry";

describe("getting the voice back (ADR-0104)", () => {
  it("tries soon at first, within the two minutes a candidate has to rejoin, then stops", () => {
    const delays = [1, 2, 3, 4, 5].map(retryDelay);
    expect(delays[0]).toBe(2_000);
    expect(delays.every((delay, n) => delay !== null && delay > (delays[n - 1] ?? 0))).toBe(true);
    expect(delays.reduce<number>((sum, delay) => sum + (delay ?? 0), 0)).toBeLessThan(120_000);
    expect(retryDelay(6)).toBeNull();
  });

  it("knows an interview that is over from one that can still be joined", () => {
    expect(interviewOver("resume-limit-reached")).toBe(true);
    expect(interviewOver("interview-already-taken")).toBe(true);
    expect(interviewOver("network")).toBe(false);
    expect(interviewOver("interview-in-use")).toBe(false);
  });
});
