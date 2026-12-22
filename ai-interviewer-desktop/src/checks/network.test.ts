import { describe, expect, it } from "vitest";
import { jitter, mbps, median, type NetworkMeasures, networkResult } from "./network";

const good: NetworkMeasures = {
  roundTrips: [38, 40, 36, 41, 39],
  uploadMbps: 24.6,
  voice: { state: "ok", rttMs: 35, jitterMs: 3, lossPercent: 0 },
};

describe("the network check", () => {
  it("passes a good connection and says what was measured", () => {
    expect(networkResult(good)).toEqual({
      check: "network",
      status: "pass",
      value: "24 Mbps up, 35 ms round trip, 3 ms jitter, 0% lost, sound ok",
    });
  });

  it("warns between the minimum and the recommended upload, and says it is enough", () => {
    const result = networkResult({ ...good, uploadMbps: 7.25 });
    expect(result.status).toBe("warn");
    expect(result.detail).toContain("7.2 Mbps is enough");
    expect(networkResult({ ...good, uploadMbps: 10 }).status).toBe("pass");
  });

  it("warns below the minimum too: the voice still works and the recording uploads later", () => {
    const result = networkResult({ ...good, uploadMbps: 4.99 });
    expect(result.status).toBe("warn");
    // 4.99 never reads as the 5 it misses.
    expect(result.detail).toContain("4.9 Mbps and the interview asks for 5");
    expect(result.detail).toContain("You can go on");
    expect(networkResult({ ...good, uploadMbps: 0.25 }).status).toBe("warn");
  });

  it("warns on a slow, jittery or lossy connection", () => {
    const voice = { state: "ok", rttMs: 35, jitterMs: 3, lossPercent: 0 } as const;
    for (const worse of [{ rttMs: 300 }, { jitterMs: 50 }, { lossPercent: 2 }]) {
      const result = networkResult({ ...good, voice: { ...voice, ...worse } });
      expect(result.status, JSON.stringify(worse)).toBe("warn");
      expect(result.detail).toContain("unsteady");
    }
  });

  it("fails only when a conversation couldn't work, and says what to do", () => {
    const voice = { state: "ok", rttMs: 35, jitterMs: 3, lossPercent: 0 } as const;
    for (const measured of [
      { ...good, uploadMbps: 0.1 },
      { ...good, voice: { ...voice, rttMs: 1_000 } },
      { ...good, voice: { ...voice, lossPercent: 30 } },
    ]) {
      const result = networkResult(measured);
      expect(result.status).toBe("fail");
      expect(result.detail).toContain("try another network");
    }
    const blocked = networkResult({ ...good, voice: { state: "blocked" } });
    expect(blocked.status).toBe("fail");
    expect(blocked.detail).toContain("hotspot");
    const offline = networkResult({ ...good, roundTrips: [] });
    expect(offline).toMatchObject({
      status: "fail",
      detail: expect.stringContaining("internet connection"),
    });
  });

  it("never blames the candidate's network for our own side", () => {
    const result = networkResult({ ...good, voice: { state: "untested" } });
    expect(result.status).toBe("warn");
    expect(result.detail).toContain("You can go on");
    // Without the sound test, the service's own round trips say how steady the line is.
    expect(result.value).toContain("39 ms round trip, 3 ms jitter");
    expect(networkResult({ ...good, uploadMbps: null }).value).toContain("upload not measured");
  });
});

describe("the measures", () => {
  it("take the middle round trip and the mean change between them", () => {
    expect(median([])).toBeNull();
    expect(median([40, 900, 42])).toBe(42);
    expect(median([10, 20])).toBe(15);
    expect(jitter([40])).toBeNull();
    expect(jitter([40, 50, 40])).toBe(10);
  });

  it("round a speed down", () => {
    expect(mbps(9.96)).toBe("9.9");
    expect(mbps(10.9)).toBe("10");
    expect(mbps(0.04)).toBe("0");
  });
});
