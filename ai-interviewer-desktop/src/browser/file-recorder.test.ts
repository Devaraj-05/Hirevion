import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SegmentPlanner, ServerTime } from "../recording/timing";
import { FileRecorder, type RecordedFile } from "./file-recorder";
import { startMediaRecording } from "./media-recording";

/** A `MediaRecorder` as Chrome's is: it says that it began only when its encoder has given it
 * something, though what was seen meanwhile is in the file, too. */
class FakeRecorder {
  static h264 = true;
  static isTypeSupported = (mime: string) => FakeRecorder.h264 || !mime.includes("avc1");
  /** What an encoder needs to get going. */
  static warmUpMs = 1_300;
  /** Whether the source sends pictures; a screen on which nothing changes may not. */
  static pictures = true;
  static all: FakeRecorder[] = [];
  state = "inactive";
  onstart: (() => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  private firstAt: number | null = null;
  constructor() {
    FakeRecorder.all.push(this);
  }
  start(): void {
    this.state = "recording";
    if (FakeRecorder.pictures) setTimeout(() => this.picture(), 40);
  }
  picture(): void {
    if (this.state !== "recording" || this.firstAt !== null) return;
    this.firstAt = performance.now();
    setTimeout(() => {
      if (this.state === "recording") this.onstart?.();
    }, FakeRecorder.warmUpMs);
  }
  stop(): void {
    this.state = "inactive";
    if (this.firstAt === null) this.onstart?.(); // for the file's head, as Chrome does
    const length = this.firstAt === null ? "" : String(performance.now() - this.firstAt);
    this.ondataavailable?.({ data: new Blob([`head${length}`]) });
    this.onstop?.();
  }
}

const lengthMs = async (bytes: Uint8Array) =>
  Number(new TextDecoder().decode(bytes).slice(4)) || null;

let kept: RecordedFile[];
let media: { readyState: "live" | "ended" };

function begin(firstSeq = 0, measure = lengthMs): FileRecorder {
  const time = new ServerTime(0, 0);
  return FileRecorder.start("screen-1", media as MediaStreamTrack, {
    time,
    planner: new SegmentPlanner(time.nowMs(), undefined, firstSeq),
    lengthMs: measure,
    sink: async (file) => {
      kept.push(file);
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
    return Math.round(one.startedAtMs - before.startedAtMs - before.durationMs);
  });

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal("MediaStream", class {});
  FakeRecorder.pictures = true;
  FakeRecorder.h264 = true;
  FakeRecorder.all = [];
  kept = [];
  media = { readyState: "live" };
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("a track's recording", () => {
  it("is ten-second files, numbered on from before, with a picture's time between them", async () => {
    const recorder = begin(7);
    await vi.advanceTimersByTimeAsync(34_000);
    await recorder.stop();
    expect(kept.map((one) => one.seq)).toEqual([7, 8, 9, 10]);
    expect(holes()).toEqual([40, 40, 40]);
    expect(kept.at(-1)?.durationMs).toBe(3_960);
  });

  it("dates a file by its first picture, not by when the encoder got going", async () => {
    const from = performance.now();
    const recorder = begin();
    await vi.advanceTimersByTimeAsync(5_000);
    await recorder.stop();
    expect(kept[0]).toMatchObject({ startedAtMs: from + 40, durationMs: 4_960 });
    // Without the file's length, the encoder's word is the best there is.
    kept = [];
    const other = begin(0, async () => Promise.reject(new Error("not a file")));
    await vi.advanceTimersByTimeAsync(5_000);
    await other.stop();
    expect(kept[0]).toMatchObject({ startedAtMs: from + 6_340, durationMs: 3_660 });
  });

  it("waits with the next file while a still screen has sent no picture", async () => {
    FakeRecorder.pictures = false;
    const recorder = begin();
    await vi.advanceTimersByTimeAsync(13_000);
    expect(FakeRecorder.all).toHaveLength(1);
    FakeRecorder.pictures = true;
    FakeRecorder.all[0]?.picture();
    await vi.advanceTimersByTimeAsync(10_000);
    await recorder.stop();
    expect(kept.map((one) => one.seq)).toEqual([0, 1, 2]);
    expect(holes()).toEqual([40, 40]);
  });

  it("never sends a file without a picture, which nothing can play", async () => {
    FakeRecorder.pictures = false;
    const recorder = begin();
    await vi.advanceTimersByTimeAsync(5_000);
    await recorder.stop();
    expect(kept).toEqual([]);
  });

  it("is H.264 where the browser makes it, and VP8 in Firefox, which doesn't", () => {
    expect(begin().format).toMatchObject({ container: "mp4", codec: "h264" });
    FakeRecorder.h264 = false;
    expect(begin().format).toMatchObject({ container: "webm", codec: "vp8" });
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

  it("starts and stops as the app's does", async () => {
    const sent: [string, number, string][] = [];
    const recording = await startMediaRecording(stream(true), {
      serverOffsetMs: 0,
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
      ["camera", 0, "mp4/h264"],
      ["camera", 1, "mp4/h264"],
      ["mic", 0, "webm/opus"],
      ["mic", 1, "webm/opus"],
    ]);
  });

  /** A sound output that starts after `startsMs`, and what happened to it. */
  function soundOutput(startsMs: number, story: string[]): void {
    vi.stubGlobal(
      "AudioContext",
      class {
        state = "suspended";
        resume = () =>
          new Promise<void>((resolve) => {
            setTimeout(() => {
              story.push("sound on");
              resolve();
            }, startsMs);
          });
        close = async () => void story.push("sound off");
      },
    );
    const { start } = FakeRecorder.prototype;
    vi.spyOn(FakeRecorder.prototype, "start").mockImplementation(function (this: FakeRecorder) {
      story.push("recording");
      start.call(this);
    });
  }

  it("keeps the sound output running from before the microphone's first file to its last", async () => {
    const story: string[] = [];
    soundOutput(300, story);
    const began = startMediaRecording(stream(true), { serverOffsetMs: 0, sink: async () => {} });
    await vi.advanceTimersByTimeAsync(300);
    const recording = await began;
    // The camera doesn't wait for the sound.
    expect(story).toEqual(["recording", "sound on", "recording"]);
    await vi.advanceTimersByTimeAsync(4_000);
    await recording.stopTrack("camera");
    expect(story).not.toContain("sound off");
    await recording.stop();
    expect(story.at(-1)).toBe("sound off");
  });

  it("records the microphone on a computer whose sound output never starts", async () => {
    const story: string[] = [];
    soundOutput(60_000, story);
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const began = startMediaRecording(stream(false), { serverOffsetMs: 0, sink: async () => {} });
    await vi.advanceTimersByTimeAsync(1_000);
    const recording = await began;
    expect(story).toEqual(["recording"]);
    await vi.advanceTimersByTimeAsync(3_000);
    expect(await recording.stop()).toMatchObject([{ track: "mic", segments: 1 }]);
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
