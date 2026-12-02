import { describe, expect, it } from "vitest";
import { FAILURES_IN_A_ROW, FrameHealth, SILENT_MS } from "./frame-health";

describe("when the face module has failed (C8-15)", () => {
  it("lets a few bad frames pass and fails on the fifth in a row, once", () => {
    const health = new FrameHealth(0);
    for (let n = 1; n < FAILURES_IN_A_ROW; n += 1) expect(health.failed(n * 100)).toBe(false);
    expect(health.failed(FAILURES_IN_A_ROW * 100)).toBe(true);
    expect(health.failed(FAILURES_IN_A_ROW * 100 + 100)).toBe(false);
  });

  it("starts the count again after a good frame", () => {
    const health = new FrameHealth(0);
    for (let n = 1; n < FAILURES_IN_A_ROW; n += 1) health.failed(n);
    expect(health.ok(10)).toBe(false);
    for (let n = 1; n < FAILURES_IN_A_ROW; n += 1) expect(health.failed(10 + n)).toBe(false);
  });

  it("fails after a long silence with no analysed frame", () => {
    const health = new FrameHealth(1_000);
    expect(health.check(1_000 + SILENT_MS - 1)).toBe(false);
    expect(health.check(1_000 + SILENT_MS)).toBe(true);
    expect(health.check(1_000 + SILENT_MS + 500)).toBe(false);
  });

  it("reports a recovery once, when frames are analysed again", () => {
    const health = new FrameHealth(0);
    expect(health.check(SILENT_MS)).toBe(true);
    expect(health.ok(SILENT_MS + 100)).toBe(true);
    expect(health.ok(SILENT_MS + 200)).toBe(false);
    expect(health.check(SILENT_MS + 300)).toBe(false);
  });
});
