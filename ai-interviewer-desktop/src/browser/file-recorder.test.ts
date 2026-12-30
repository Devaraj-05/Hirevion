import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SegmentPlanner, ServerTime } from "../recording/timing";
import { FileRecorder, type RecordedFile } from "./file-recorder";
import { startMediaRecording } from "./media-recording";

/** A `MediaRecorder` as Chrome's is: it begins with the first picture, which a screen on which
 * nothing changes may not send. */
class FakeRecorder {
  static isTypeSupported = () => true;
  static pictures = true;
  static all: FakeRecorder[] = [];
  state = "inactive";
  onstart: (() => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  private seen = false;
  constructor() {
    FakeRecorder.all.push(this);
  }
  start(): void {
    this.state = "recording";
    if (FakeRecorder.pictures) setTimeout(() => this.picture(), 40);
  }
  picture(): void {
    if (this.state !== "recording" || this.seen) return;
    this.seen = true;
    this.onstart?.();
  }
  stop(): void {
    this.state = "inactive";
    if (!this.seen) this.onstart?.(); // for the file's head, as Chrome does
    this.ondataavailable?.({ data: new Blob([this.seen ? "head and pictures" : "head"]) });
    this.onstop?.();
  }
}

let kept: RecordedFile[];
let media: { readyState: "live" | "ended" };

function begin(firstSeq = 0): FileRecorder {
  const time = new ServerTime(0, 0);
  return FileRecorder.start("screen-1", media as MediaStreamTrack, {
    time,
    planner: new SegmentPlanner(time.nowMs(), undefined, firstSeq),
    sink: async (segment) => {
      kept.push(segment);
    },
    onError: (message) => {
      throw new Error(message);
    },
  });
}

/** The time between the end of each file and the start of the next. */
const holes = () =>
  kept.slice(1).map((one, at) => {
    const before = kept[at] as RecordedFile;
    return one.startedAtMs - before.startedAtMs - before.durationMs;
  });

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal("MediaStream", class {});
  FakeRecorder.pictures = true;
  FakeRecorder.all = [];
  kept = [];
  media = { readyState: "live" };
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a track's recording", () => {
  it("is ten-second files with nothing between them, numbered on from before", async () => {
    const recorder = begin(7);
    await vi.advanceTimersByTimeAsync(34_000);
    await recorder.stop();
    expect(kept.map((one) => one.seq)).toEqual([7, 8, 9, 10]);
    expect(holes()).toEqual([0, 0, 0]);
    expect(kept.at(-1)?.durationMs).toBe(3_960);
  });

  it("goes on with a file until the next has a picture, so a still screen has no hole", async () => {
    const recorder = begin();
    await vi.advanceTimersByTimeAsync(9_000);
    FakeRecorder.pictures = false; // nothing on the screen changes
    await vi.advanceTimersByTimeAsync(4_000);
    expect(kept).toEqual([]);
    FakeRecorder.all.at(-1)?.picture();
    FakeRecorder.pictures = true;
    await vi.advanceTimersByTimeAsync(10_000);
    await recorder.stop();
    expect(kept.map((one) => one.seq)).toEqual([0, 1, 2]);
    expect(holes()).toEqual([0, 0]);
    expect(kept[0]?.durationMs).toBe(12_960);
  });

  it("sends what it has before the server takes the screen for stopped, and shows the hole", async () => {
    const recorder = begin();
    await vi.advanceTimersByTimeAsync(9_000);
    FakeRecorder.pictures = false;
    await vi.advanceTimersByTimeAsync(7_000);
    expect(kept.map((one) => one.seq)).toEqual([0]);
    expect(kept[0]?.durationMs).toBeLessThan(16_000);
    await vi.advanceTimersByTimeAsync(20_000);
    FakeRecorder.all.at(-1)?.picture();
    await vi.advanceTimersByTimeAsync(1_000);
    await recorder.stop();
    expect(kept.map((one) => one.seq)).toEqual([0, 3]);
  });

  it("never sends a file without a picture, which nothing can play", async () => {
    FakeRecorder.pictures = false;
    const recorder = begin();
    await vi.advanceTimersByTimeAsync(5_000);
    await recorder.stop();
    expect(kept).toEqual([]);
  });

  it("ends by itself when the camera, the microphone or the screen is taken away", async () => {
    begin();
    await vi.advanceTimersByTimeAsync(4_000);
    media.readyState = "ended";
    await vi.advanceTimersByTimeAsync(60_000);
    expect(kept.map((one) => one.seq)).toEqual([0]);
    expect(FakeRecorder.all).toHaveLength(1);
  });
});

describe("the camera's and the microphone's recording", () => {
  const stream = (camera: boolean) =>
    ({
      getVideoTracks: () => (camera ? [media] : []),
      getAudioTracks: () => [media],
    }) as unknown as MediaStream;

  it("starts and stops as the app's does, with the same numbers for both", async () => {
    const sent: [string, number, string][] = [];
    const recording = await startMediaRecording(stream(true), {
      serverOffsetMs: 0,
      firstSeq: 4,
      sink: async (meta) => {
        sent.push([meta.track, meta.seq, `${meta.container}/${meta.codec}`]);
      },
    });
    expect(recording.tracks).toEqual(["camera", "mic"]);
    await vi.advanceTimersByTimeAsync(12_000);
    expect(await recording.stopTrack("mic")).toMatchObject({ track: "mic", segments: 2 });
    expect(await recording.stopTrack("mic")).toBeNull();
    expect((await recording.stop()).map((one) => [one.track, one.segments])).toEqual([
      ["camera", 2],
    ]);
    expect(sent.sort()).toEqual([
      ["camera", 4, "webm/vp8"],
      ["camera", 5, "webm/vp8"],
      ["mic", 4, "webm/opus"],
      ["mic", 5, "webm/opus"],
    ]);
  });

  it("doesn't pretend to have begun, and says what went wrong later", async () => {
    const problems: string[] = [];
    const wanted = {
      serverOffsetMs: 0,
      sink: async () => Promise.reject(new Error("the store is full")),
      onError: (track: string, message: string) => problems.push(`${track}: ${message}`),
    };
    const recording = await startMediaRecording(stream(false), wanted);
    await vi.advanceTimersByTimeAsync(11_000);
    expect(problems).toEqual(["mic: the store is full"]);
    await recording.stop();
    vi.stubGlobal(
      "MediaRecorder",
      class extends FakeRecorder {
        override start(): void {
          throw new Error("no encoder");
        }
      },
    );
    await expect(startMediaRecording(stream(true), wanted)).rejects.toThrow("no encoder");
  });
});
