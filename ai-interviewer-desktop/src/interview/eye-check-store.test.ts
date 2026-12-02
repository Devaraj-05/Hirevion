import { describe, expect, it } from "vitest";
import { type EyeCheck, eyeCheckEvent, eyeCheckStore } from "./eye-check-store";

const at = (yaw: number, pitch: number) => ({ yaw, pitch, eyeX: 0, eyeY: 0 });
const CHECK: EyeCheck = {
  verdict: "passed",
  corners: {
    topLeft: at(0.1, 0.3),
    topRight: at(-0.1, 0.3),
    bottomRight: at(-0.1, 0.5),
    bottomLeft: at(0.1, 0.5),
  },
  centre: at(0, 0.4),
  at: "2026-12-02T16:00:00.000Z",
};

function memory(): Storage {
  const items = new Map<string, string>();
  return {
    get length() {
      return items.size;
    },
    clear: () => items.clear(),
    getItem: (key) => items.get(key) ?? null,
    key: (index) => [...items.keys()][index] ?? null,
    removeItem: (key) => void items.delete(key),
    setItem: (key, value) => void items.set(key, value),
  };
}

describe("the eye check kept for its interview (C8-16)", () => {
  it("is kept per interview and marked once it has been sent", () => {
    const store = eyeCheckStore(memory());
    expect(store.load("iv-1")).toBeNull();
    store.save("iv-1", CHECK);
    expect(store.load("iv-1")).toEqual({ ...CHECK, sent: false });
    expect(store.load("iv-2")).toBeNull();
    store.markSent("iv-1");
    expect(store.load("iv-1")?.sent).toBe(true);
  });

  it("works without storage at all (a private window, blocked site data)", () => {
    const store = eyeCheckStore(null);
    store.save("iv-1", CHECK);
    expect(store.load("iv-1")).toBeNull();
  });

  it("ignores what isn't an eye check", () => {
    const storage = memory();
    storage.setItem("hv:eye-check:iv-1", "{not json");
    expect(eyeCheckStore(storage).load("iv-1")).toBeNull();
  });
});

describe("the eye check's proctoring event", () => {
  it("is information when passed, with the numbers only", () => {
    // Sent once the interview's proctoring session is open, so it carries the sending time.
    const event = eyeCheckEvent(CHECK, "2026-12-02T16:05:00.000Z");
    expect(event).toMatchObject({
      event: "GAZE_CALIBRATED",
      source: "camera",
      started_at: "2026-12-02T16:05:00.000Z",
      duration_ms: 0,
      evidence: [],
    });
    expect(event.details).toMatchObject({ reason: null, centre: CHECK.centre, taken_at: CHECK.at });
    expect(Object.keys(event.details.corners as object)).toHaveLength(4);
  });

  it("is a failure with its reason when the centre wasn't looked at", () => {
    const event = eyeCheckEvent({ ...CHECK, verdict: "failed", reason: "not_centred" }, CHECK.at);
    expect(event.event).toBe("GAZE_CALIBRATION_FAILED");
    expect(event.details.reason).toBe("not_centred");
  });
});
