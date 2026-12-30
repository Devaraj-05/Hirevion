import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SEGMENT_MS } from "./timing";

/** Rust's side: it keeps every segment it is given, and says which number comes next. */
const rust = vi.hoisted(() => ({
  stored: [] as { track: string; seq: number }[],
  now: () => 0,
}));

vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (command: string, _bytes?: unknown, options?: { headers: Headers }) => {
    if (command === "recording_clock") {
      // As `SegmentStore::next_seq` counts: each track goes on after its own highest number.
      const next = (track: string) => Math.max(-1, ...numbers(track)) + 1;
      return { server_offset_ms: 0, first_seq: { camera: next("camera"), mic: next("mic") } };
    }
    const headers = options?.headers as unknown as Record<string, string>;
    rust.stored.push({ track: headers["x-hv-track"] ?? "", seq: Number(headers["x-hv-seq"]) });
    return {};
  },
}));

/** Enough of a MediaRecorder: it hands over one chunk when it stops. */
class FakeRecorder {
  static isTypeSupported = () => true;
  state = "inactive";
  onstart: (() => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  ondataavailable: ((event: { data: Blob }) => void) | null = null;

  start() {
    this.state = "recording";
    this.onstart?.();
  }

  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["footage"]) });
    this.onstop?.();
  }
}

class FakeStream {
  constructor(private readonly tracks: { kind: string }[]) {}
  getVideoTracks = () => this.tracks.filter((track) => track.kind === "video");
  getAudioTracks = () => this.tracks.filter((track) => track.kind === "audio");
}

const stream = () => new FakeStream([{ kind: "video" }, { kind: "audio" }]) as never;

const numbers = (track: string) =>
  rust.stored.filter((segment) => segment.track === track).map((segment) => segment.seq);

// The voice was lost and the app joined again, the page was reloaded, or the app restarted (Q129).
describe("a recording that is stopped and started again in the same interview", () => {
  beforeEach(() => {
    rust.stored.length = 0;
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance", "Date"] });
    vi.stubGlobal("MediaRecorder", FakeRecorder);
    vi.stubGlobal("MediaStream", FakeStream);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("never uses a number twice, for the camera or the microphone", async () => {
    const { startMediaRecording } = await import("./recorder");
    const first = await startMediaRecording(stream(), { forceMediaRecorder: true });
    await vi.advanceTimersByTimeAsync(2.5 * SEGMENT_MS);
    await first.stop();
    expect(numbers("camera")).toEqual([0, 1, 2]);

    const second = await startMediaRecording(stream(), { forceMediaRecorder: true });
    await vi.advanceTimersByTimeAsync(1.5 * SEGMENT_MS);
    await second.stop();

    for (const track of ["camera", "mic"]) {
      expect(numbers(track)).toEqual([0, 1, 2, 3, 4]);
    }
  });

  it("skips no number on a track that was a segment behind", async () => {
    const { startMediaRecording } = await import("./recorder");
    rust.stored.push({ track: "camera", seq: 0 }, { track: "camera", seq: 1 });
    rust.stored.push({ track: "mic", seq: 0 });
    const recording = await startMediaRecording(stream(), { forceMediaRecorder: true });
    await vi.advanceTimersByTimeAsync(1.5 * SEGMENT_MS);
    await recording.stop();
    expect(numbers("camera")).toEqual([0, 1, 2, 3]);
    expect(numbers("mic")).toEqual([0, 1, 2]);
  });
});
