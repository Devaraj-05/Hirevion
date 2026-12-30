import { describe, expect, it, vi } from "vitest";
import { LIVE_PUBLISH, type LinkDeps, LinkWatch, type Report, VideoThrottle } from "./link-watch";
import { LIVE_VIDEO_KBPS, UploadLimiter, type UploadPlan } from "./upload-limit";

const report = (...stats: object[]): Report => new Map(stats.map((stat, index) => [index, stat]));

/** A watched call: the test sets what the statistics say, then looks. */
function call() {
  const world = {
    now: 0,
    received: 0,
    lost: 0,
    up: 0,
    rtt: 0.04,
    serverRtt: 0.04,
    speaking: true,
    poor: false,
  };
  const plans: UploadPlan[] = [];
  const gaps: number[] = [];
  let run: (() => void) | null = null;
  const deps: LinkDeps = {
    microphone: async () =>
      report(
        {
          type: "candidate-pair",
          availableOutgoingBitrate: 2_500_000,
          currentRoundTripTime: world.rtt,
        },
        { type: "remote-inbound-rtp", fractionLost: world.up, roundTripTime: world.serverRtt },
      ),
    interviewer: async () =>
      report({ type: "inbound-rtp", packetsReceived: world.received, packetsLost: world.lost }),
    speaking: () => world.speaking,
    poor: () => world.poor,
    apply: (plan) => plans.push(plan),
    onGap: (seconds) => gaps.push(seconds),
    now: () => world.now,
    repeat: (tick) => {
      run = tick;
      return () => {
        run = null;
      };
    },
  };
  const watch = new LinkWatch(10, deps);
  /** Two seconds of the call: four looks, `packets` of the voice arriving in each. */
  const pass = async (looks: number, packets = 25) => {
    for (let count = 0; count < looks; count += 1) {
      world.now += 500;
      world.received += packets;
      await watch.look();
    }
  };
  return { world, watch, plans, gaps, pass, running: () => run !== null };
}

const ceiling = new UploadLimiter(10).ceilingKbps;

describe("LinkWatch", () => {
  it("limits the uploads from the first moment, by what the check measured", async () => {
    const { watch, plans, pass, running } = call();
    watch.start();
    expect(plans).toEqual([{ uploadKbps: ceiling, video: "full" }]);
    // A healthy call changes nothing, so nothing more is sent to Rust.
    await pass(12);
    expect(plans).toHaveLength(1);
    watch.stop();
    expect(running()).toBe(false);
  });

  it("cuts the uploads when the voice loses packets on the way up", async () => {
    const { world, watch, plans, pass } = call();
    watch.start();
    await pass(4);
    world.up = 0.1;
    await pass(4);
    expect(plans.at(-1)).toEqual({ uploadKbps: Math.round(ceiling / 2), video: "low" });
  });

  it("goes by the browser's own round trip, not by the media server's clock", async () => {
    const { world, watch, plans, pass } = call();
    watch.start();
    world.rtt = 0.02;
    await pass(4);
    world.serverRtt = 1.062;
    await pass(4);
    expect(plans).toHaveLength(1);
    world.rtt = 0.9;
    await pass(4);
    expect(plans.at(-1)?.uploadKbps).toBeLessThan(ceiling);
  });

  it("cuts them when the interviewer's voice arrives with holes", async () => {
    const { world, watch, plans, pass } = call();
    watch.start();
    await pass(4);
    world.lost += 20;
    await pass(4);
    expect(plans.at(-1)?.uploadKbps).toBeLessThan(ceiling);
  });

  it("cuts them when LiveKit calls the connection poor", async () => {
    const { world, watch, plans, pass } = call();
    watch.start();
    world.poor = true;
    await pass(4);
    expect(plans.at(-1)?.uploadKbps).toBeLessThan(ceiling);
  });

  it("tells of a stalled voice once, and cuts the uploads while it lasts", async () => {
    const { watch, plans, gaps, pass } = call();
    watch.start();
    await pass(4);
    await pass(6, 0);
    expect(gaps).toEqual([]);
    expect(plans.at(-1)?.uploadKbps).toBeLessThan(ceiling);
    await pass(6);
    expect(gaps).toEqual([3.5]);
  });

  it("gives everything to the call while it reconnects, and tells of it once", async () => {
    const { world, watch, plans, gaps, pass } = call();
    watch.start();
    await pass(8);
    watch.reconnecting();
    expect(plans.at(-1)).toEqual({ uploadKbps: 250, video: "least" });
    world.now += 6_000;
    watch.reconnected();
    expect(gaps).toEqual([6]);
    await pass(8);
    expect(gaps).toEqual([6]);
  });

  it("keeps going when the statistics can't be read", async () => {
    const { watch, plans } = call();
    const broken = new LinkWatch(10, {
      microphone: () => Promise.reject(new Error("closed")),
      interviewer: () => Promise.reject(new Error("closed")),
      speaking: () => true,
      poor: () => false,
      apply: (plan) => plans.push(plan),
      onGap: vi.fn(),
      now: () => 0,
      repeat: () => () => undefined,
    });
    watch.stop();
    for (let count = 0; count < 8; count += 1) await broken.look();
    expect(plans.at(-1)?.uploadKbps).toBe(ceiling);
  });
});

describe("what the app publishes", () => {
  it("puts the voice first and the live picture last", () => {
    expect(LIVE_PUBLISH.audioPreset?.priority).toBe("high");
    expect(LIVE_PUBLISH.videoEncoding?.priority).toBe("low");
  });

  it("sends no more live video than the upload limit leaves room for", () => {
    const layers = LIVE_PUBLISH.videoSimulcastLayers ?? [];
    const total =
      (LIVE_PUBLISH.videoEncoding?.maxBitrate ?? 0) +
      layers.reduce((sum, layer) => sum + layer.encoding.maxBitrate, 0);
    expect(total / 1_000).toBeLessThanOrEqual(LIVE_VIDEO_KBPS);
  });
});

describe("VideoThrottle", () => {
  it("scales each layer from what it was published with, and back", async () => {
    const encodings = [{ maxBitrate: 160_000 }, { maxBitrate: 500_000 }];
    const sender = {
      getParameters: () => ({ encodings: encodings.map((encoding) => ({ ...encoding })) }),
      setParameters: async (next: RTCRtpSendParameters) => {
        next.encodings.forEach((encoding, index) => {
          encodings[index] = { maxBitrate: encoding.maxBitrate ?? 0 };
        });
      },
    } as unknown as RTCRtpSender;
    const throttle = new VideoThrottle();
    await throttle.set(sender, "low");
    expect(encodings.map((encoding) => encoding.maxBitrate)).toEqual([64_000, 200_000]);
    await throttle.set(sender, "least");
    expect(encodings.map((encoding) => encoding.maxBitrate)).toEqual([24_000, 75_000]);
    await throttle.set(sender, "full");
    expect(encodings.map((encoding) => encoding.maxBitrate)).toEqual([160_000, 500_000]);
    await throttle.set(undefined, "low");
  });
});
