import { describe, expect, it, vi } from "vitest";
import { checkNetwork, measuredUpload, measureNetwork, type NetworkDeps } from "./measure-network";

const room = { livekit_url: "wss://lk", sender_token: "a", receiver_token: "b" };
function deps(over: Partial<NetworkDeps> = {}): NetworkDeps {
  return {
    roundTrip: vi.fn().mockResolvedValue({ rtt_ms: 40 }),
    upload: vi.fn().mockResolvedValue({ mbps: 12 }),
    room: vi.fn().mockResolvedValue(room),
    voice: vi
      .fn()
      .mockResolvedValue({ state: "ok", rttMs: 38, jitterMs: 2, lossPercent: 0 } as const),
    ...over,
  };
}

describe("measuring the network", () => {
  it("leaves out the first round trip, which also opens the connection", async () => {
    const times = [900, 40, 42, 41, 43, 40, 44];
    const given = deps({
      roundTrip: vi.fn().mockImplementation(async () => ({ rtt_ms: times.shift() ?? 0 })),
    });
    expect((await measureNetwork("iv", given)).roundTrips).toEqual([40, 42, 41, 43, 40, 44]);
  });

  it("uploads and tests the sound one after the other, and keeps the upload speed", async () => {
    const order: string[] = [];
    const given = deps({
      upload: async () => {
        order.push("upload starts");
        await Promise.resolve();
        order.push("upload ends");
        return { mbps: 6.5 };
      },
      voice: async () => {
        order.push("sound");
        return { state: "ok", rttMs: 38, jitterMs: 2, lossPercent: 0 };
      },
    });
    expect((await checkNetwork("iv", given)).status).toBe("warn");
    expect(order).toEqual(["upload starts", "upload ends", "sound"]);
    expect(measuredUpload()).toBe(6.5);
  });

  it("stops at once when the service can't be reached", async () => {
    const given = deps({ roundTrip: vi.fn().mockRejectedValue({ code: "network" }) });
    expect((await checkNetwork("iv", given)).status).toBe("fail");
    expect(given.roundTrip).toHaveBeenCalledTimes(2);
    expect(given.upload).not.toHaveBeenCalled();
    expect(given.room).not.toHaveBeenCalled();
  });

  it("goes on when our media server has no room to give", async () => {
    const given = deps({ room: vi.fn().mockRejectedValue({ code: "media-unavailable" }) });
    expect(await checkNetwork("iv", given)).toMatchObject({
      status: "warn",
      detail: expect.stringContaining("You can go on"),
    });
  });

  it("holds the candidate back when the room is there and no sound comes through", async () => {
    const given = deps({ voice: vi.fn().mockResolvedValue({ state: "blocked" }) });
    expect((await checkNetwork("iv", given)).status).toBe("fail");
  });

  it("still tests the sound when the upload couldn't be measured", async () => {
    const given = deps({ upload: vi.fn().mockRejectedValue({ code: "rate-limited" }) });
    const result = await checkNetwork("iv", given);
    expect(result.status).toBe("pass");
    expect(result.value).toContain("upload not measured");
  });
});
