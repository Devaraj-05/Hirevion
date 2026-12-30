import { describe, expect, it } from "vitest";
import { testVoice, voicePath } from "./network-media";

const report = (...stats: object[]) => new Map(stats.map((stat, index) => [index, stat]));
const heard = (packetsReceived: number, packetsLost: number, jitter = 0.004) =>
  report(
    { type: "codec", mimeType: "audio/opus" },
    { type: "inbound-rtp", kind: "audio", packetsReceived, packetsLost, jitter },
  );
const answered = (roundTripTime: number, fractionLost = 0) =>
  report({
    type: "remote-inbound-rtp",
    kind: "audio",
    roundTripTime,
    fractionLost,
    jitter: 0.002,
  });

describe("the sound test", () => {
  it("reads the round trip, the jitter and the loss from both ends", () => {
    expect(voicePath(answered(0.048), heard(196, 4))).toEqual({
      state: "ok",
      rttMs: 48,
      jitterMs: 4,
      lossPercent: 2,
    });
  });

  it("times the round trip itself, whatever the media server's clock makes of it", () => {
    // Seen: a second by the server's report, on a path of a few milliseconds.
    const speaker = report(
      ...answered(1.062).values(),
      { type: "candidate-pair", nominated: false, currentRoundTripTime: 0.4 },
      { type: "candidate-pair", nominated: true, currentRoundTripTime: 0.004 },
    );
    expect(voicePath(speaker, heard(200, 0))).toMatchObject({ rttMs: 4 });
  });

  it("takes the worse of the two ends' losses", () => {
    expect(voicePath(answered(0.05, 0.12), heard(200, 0))).toMatchObject({ lossPercent: 12 });
  });

  it("calls a path with almost no sound blocked, not lossy", () => {
    expect(voicePath(answered(0.05), heard(12, 0))).toEqual({ state: "blocked" });
    expect(voicePath(undefined, undefined)).toEqual({ state: "blocked" });
  });

  it("works without the speaker's report, which may come late", () => {
    expect(voicePath(report(), heard(200, 0))).toMatchObject({ state: "ok", rttMs: null });
  });

  it("isn't run when the server has no media server to test against", async () => {
    const nothing = { livekit_url: null, sender_token: null, receiver_token: null };
    expect(await testVoice(nothing)).toEqual({ state: "untested" });
  });
});
