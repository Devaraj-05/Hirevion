import { describe, expect, it } from "vitest";
import { LIVE_VIDEO_KBPS, type LinkSample, UploadLimiter, VOICE_KBPS } from "./upload-limit";

const well = (atMs: number, over: Partial<LinkSample> = {}): LinkSample => ({
  atMs,
  lossPercent: 0,
  rttMs: 40,
  availableKbps: 3_000,
  suffering: false,
  reconnecting: false,
  ...over,
});
const lossy = (atMs: number) => well(atMs, { lossPercent: 12 });

/** Feeds a sample every two seconds from `from` to `to`, as the screen does. */
function run(limiter: UploadLimiter, from: number, to: number, over: Partial<LinkSample> = {}) {
  let plan = limiter.plan;
  for (let at = from; at <= to; at += 2_000) plan = limiter.update(well(at, over));
  return plan;
}

describe("the upload limit", () => {
  it("starts at 60% of the measured speed, less what the voice and live video need", () => {
    const limiter = new UploadLimiter(10);
    expect(limiter.plan).toEqual({
      uploadKbps: 6_000 - VOICE_KBPS - LIVE_VIDEO_KBPS,
      video: "full",
    });
  });

  it("takes an unmeasured connection for the minimum, 5 Mbps", () => {
    expect(new UploadLimiter(null).ceilingKbps).toBe(new UploadLimiter(5).ceilingKbps);
    expect(new UploadLimiter(null).ceilingKbps).toBe(2_210);
  });

  it("halves at once when the voice loses packets, and the live video steps down with it", () => {
    const limiter = new UploadLimiter(10);
    const first = limiter.update(lossy(0));
    expect(first).toEqual({ uploadKbps: Math.round(limiter.ceilingKbps / 2), video: "low" });
    expect(limiter.update(lossy(2_000))).toEqual({
      uploadKbps: Math.round(first.uploadKbps / 2),
      video: "least",
    });
  });

  it("also cuts on a round trip it made itself, a starved call, and a voice that stopped", () => {
    for (const over of [{ rttMs: 450 }, { availableKbps: 150 }, { suffering: true }]) {
      const limiter = new UploadLimiter(10);
      limiter.update(well(0));
      expect(limiter.update(well(2_000, over)).uploadKbps, JSON.stringify(over)).toBeLessThan(
        limiter.ceilingKbps,
      );
    }
  });

  it("doesn't punish a line that is always slow to answer", () => {
    const limiter = new UploadLimiter(10);
    expect(run(limiter, 0, 20_000, { rttMs: 350 }).uploadKbps).toBe(limiter.ceilingKbps);
  });

  it("never stops the uploads, however bad it gets", () => {
    const limiter = new UploadLimiter(10);
    for (let at = 0; at < 60_000; at += 2_000) limiter.update(lossy(at));
    expect(limiter.plan.uploadKbps).toBe(limiter.floorKbps);
    expect(limiter.floorKbps).toBe(250);
    // Even a line too slow for its own video keeps a little for the recording.
    const slow = new UploadLimiter(0.5);
    expect(slow.floorKbps).toBe(64);
    expect(slow.plan.uploadKbps).toBe(64);
  });

  it("speeds up slowly, only after ten healthy seconds, up to where it started", () => {
    const limiter = new UploadLimiter(10);
    const cut = limiter.update(lossy(0)).uploadKbps;
    expect(run(limiter, 2_000, 10_000).uploadKbps).toBe(cut);
    const later = run(limiter, 12_000, 20_000).uploadKbps;
    expect(later).toBeGreaterThan(cut);
    // A minute on it is still short of the ceiling: up slowly, down at once.
    expect(run(limiter, 22_000, 40_000).uploadKbps).toBeLessThan(limiter.ceilingKbps);
    expect(run(limiter, 42_000, 200_000).uploadKbps).toBe(limiter.ceilingKbps);
  });

  it("starts the ten seconds again after a doubtful moment", () => {
    const limiter = new UploadLimiter(10);
    const cut = limiter.update(lossy(0)).uploadKbps;
    run(limiter, 2_000, 10_000);
    // 3% is neither healthy nor bad: hold.
    expect(limiter.update(well(12_000, { lossPercent: 3 })).uploadKbps).toBe(cut);
    expect(run(limiter, 14_000, 22_000).uploadKbps).toBe(cut);
  });

  it("gives the live video back last, a level at a time", () => {
    const limiter = new UploadLimiter(10);
    limiter.update(lossy(0));
    limiter.update(lossy(2_000));
    let at = 4_000;
    while (limiter.plan.uploadKbps < limiter.ceilingKbps) {
      expect(limiter.plan.video).toBe("least");
      limiter.update(well(at));
      at += 2_000;
    }
    expect(run(limiter, at, at + 16_000).video).toBe("least");
    expect(run(limiter, at + 18_000, at + 24_000).video).toBe("low");
    expect(run(limiter, at + 26_000, at + 50_000).video).toBe("full");
  });

  it("leaves the connection to the call while it is being made again", () => {
    const limiter = new UploadLimiter(10);
    const during = limiter.update(well(0, { reconnecting: true }));
    expect(during).toEqual({ uploadKbps: limiter.floorKbps, video: "least" });
    expect(run(limiter, 2_000, 8_000).uploadKbps).toBe(limiter.floorKbps);
    expect(run(limiter, 10_000, 20_000).uploadKbps).toBeGreaterThan(limiter.floorKbps);
  });

  it("doesn't take its own throttled video for a weak connection", () => {
    // What WebRTC believes it could send follows what it does send. With the live video at its
    // least that stays under the "starved" line on any connection, and uploads that wait for it
    // to grow stay at the floor for minutes after a short drop.
    const limiter = new UploadLimiter(10);
    limiter.update(well(0, { reconnecting: true }));
    const after = run(limiter, 2_000, 40_000, { availableKbps: 180 });
    expect(after.uploadKbps).toBeGreaterThan(limiter.floorKbps * 4);
    // A line that really is weak loses packets or queues them, and that still counts.
    expect(limiter.update(well(42_000, { availableKbps: 180, rttMs: 450 })).uploadKbps).toBe(
      Math.round(after.uploadKbps / 2),
    );
  });

  it("gives a returning video time before it believes the estimate again", () => {
    const limiter = new UploadLimiter(10);
    limiter.update(well(0, { reconnecting: true }));
    let at = 2_000;
    while (limiter.plan.video === "least" && at < 600_000) {
      limiter.update(well(at, { availableKbps: 180 }));
      at += 2_000;
    }
    expect(run(limiter, at, at + 6_000, { availableKbps: 180 })).toEqual({
      uploadKbps: limiter.ceilingKbps,
      video: "low",
    });
    // Still so low once the picture has been going for a while: now it says something.
    expect(run(limiter, at + 8_000, at + 10_000, { availableKbps: 180 }).video).toBe("least");
  });

  it("holds without news: an unknown isn't a problem", () => {
    const limiter = new UploadLimiter(10);
    const unknown = { lossPercent: null, rttMs: null, availableKbps: null };
    expect(run(limiter, 0, 30_000, unknown).uploadKbps).toBe(limiter.ceilingKbps);
  });
});
