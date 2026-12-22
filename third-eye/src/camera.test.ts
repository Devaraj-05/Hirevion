import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  actualFacing,
  type CapturedTrack,
  cameraConstraints,
  captureOptions,
  MUTED_MS,
  needsTurning,
  nextFacing,
  sending,
  watchMuted,
} from "./camera";

describe("switching the phone's camera", () => {
  it("flips between the rear and the front camera", () => {
    expect(nextFacing("environment")).toBe("user");
    expect(nextFacing("user")).toBe("environment");
  });

  it("asks to turn the phone sideways while its picture is taller than wide", () => {
    expect(needsTurning(720, 1280)).toBe(true);
    expect(needsTurning(1280, 720)).toBe(false);
    expect(needsTurning(0, 0)).toBe(false); // no picture yet
  });

  it("keeps 720p at 15 fps whichever camera it uses", () => {
    expect(captureOptions("user")).toEqual({
      facingMode: "user",
      resolution: { width: 1280, height: 720, frameRate: 15 },
    });
    expect(captureOptions("environment").facingMode).toBe("environment");
  });
});

describe("opening the camera again", () => {
  it("uses the camera the candidate chose", () => {
    expect(cameraConstraints("user").video).toMatchObject({ facingMode: { ideal: "user" } });
    expect(cameraConstraints("environment").audio).toBe(false);
  });

  it("reports the camera that really films, when the phone says", () => {
    expect(actualFacing("environment", { facingMode: "user" })).toBe("user");
    expect(actualFacing("user", {})).toBe("user");
    expect(actualFacing("environment", { facingMode: "left" })).toBe("environment");
  });
});

class FakeTrack implements CapturedTrack {
  muted = false;
  private readonly handlers = new Map<string, Set<() => void>>();
  addEventListener(type: string, handler: () => void) {
    this.handlers.set(type, (this.handlers.get(type) ?? new Set()).add(handler));
  }
  removeEventListener(type: string, handler: () => void) {
    this.handlers.get(type)?.delete(handler);
  }
  mute(muted: boolean) {
    this.muted = muted;
    for (const handler of this.handlers.get(muted ? "mute" : "unmute") ?? []) handler();
  }
}

describe("a camera the phone mutes", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it("counts as lost only when it stays muted (a call), not for a moment", () => {
    const track = new FakeTrack();
    const lost = vi.fn();
    watchMuted(track, lost);
    track.mute(true);
    vi.advanceTimersByTime(MUTED_MS - 1);
    track.mute(false);
    vi.advanceTimersByTime(MUTED_MS);
    expect(lost).not.toHaveBeenCalled();
    track.mute(true);
    vi.advanceTimersByTime(MUTED_MS);
    expect(lost).toHaveBeenCalledOnce();
  });

  it("isn't watched any more once it is let go", () => {
    const track = new FakeTrack();
    const lost = vi.fn();
    const stop = watchMuted(track, lost);
    track.mute(true);
    stop();
    vi.advanceTimersByTime(MUTED_MS * 2);
    expect(lost).not.toHaveBeenCalled();
  });

  it("opens as soon as it sends a picture, and is busy when it never does", async () => {
    const track = new FakeTrack();
    await sending(track);
    track.muted = true;
    const opened = sending(track);
    track.mute(false);
    await opened;
    track.muted = true;
    const held = expect(sending(track)).rejects.toMatchObject({ name: "NotReadableError" });
    vi.advanceTimersByTime(MUTED_MS);
    await held;
  });
});
