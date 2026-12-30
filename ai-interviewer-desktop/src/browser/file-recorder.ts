import { chooseRecorderFormat, type Format, type RecorderFormat } from "../recording/formats";
import { planRotation, type SegmentPlanner, type ServerTime } from "../recording/timing";
import type { SegmentTrack } from "./segments";

/**
 * Records one track in ten-second files with `MediaRecorder`, each of which plays by itself.
 *
 * Every track of an interview in a browser is recorded this way, where the app encodes the camera
 * and the microphone frame by frame: that happens on the page's own thread, and while the page is
 * busy the frames are lost, the sound with them. A `MediaRecorder` goes on by itself.
 */

const BITS_PER_SECOND: Record<SegmentTrack, number> = {
  "screen-1": 700_000,
  camera: 1_000_000,
  mic: 32_000,
};
const H264: RecorderFormat = {
  container: "mp4",
  codec: "h264",
  recorderMime: "video/mp4;codecs=avc1",
};

/**
 * Pictures are H.264 wherever a browser makes it (Chrome, Edge, Safari; often in hardware), and
 * VP8 elsewhere (Firefox). Not VP8 in Chrome: its encoder spends on a picture whatever time there
 * is until the next one, on every processor core. The stiller the screen, the longer that is: a
 * second for each picture, in which nothing else on the computer gets done.
 */
export function fileFormat(
  track: SegmentTrack,
  supported: (mime: string) => boolean,
): RecorderFormat | null {
  if (track === "mic") return chooseRecorderFormat("mic", supported);
  return supported(H264.recorderMime) ? H264 : chooseRecorderFormat("camera", supported);
}

export interface RecordedFile extends Format {
  seq: number;
  startedAtMs: number;
  durationMs: number;
}

export interface FileRecorderDeps {
  time: ServerTime;
  planner: SegmentPlanner;
  bitsPerSecond?: number | undefined;
  /** How long a file plays, from its first picture or sound to its last; null when unknown. */
  lengthMs(bytes: Uint8Array<ArrayBuffer>): Promise<number | null>;
  sink(file: RecordedFile, bytes: Uint8Array<ArrayBuffer>): Promise<void>;
  onError(message: string): void;
}

interface Part {
  recorder: MediaRecorder;
  seq: number;
  /** When it was told to record. */
  askedAtMs: number;
  /** When the browser said that it does, with the first picture or sound it had encoded. */
  beganAtMs: number | null;
  /** When it was told to stop. */
  endedAtMs: number | null;
}

/** A file that has no picture yet isn't ended: a browser sends one of the screen only when
 * something on it changes. */
const LOOK_AGAIN_MS = 500;

export class FileRecorder {
  private current: Part | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private lastSeq = -1;
  private running = true;
  private readonly pending = new Set<Promise<void>>();

  private constructor(
    readonly track: SegmentTrack,
    private readonly media: MediaStreamTrack,
    readonly format: RecorderFormat,
    private readonly deps: FileRecorderDeps,
  ) {}

  static start(track: SegmentTrack, media: MediaStreamTrack, deps: FileRecorderDeps): FileRecorder {
    const format = fileFormat(track, (mime) => MediaRecorder.isTypeSupported(mime));
    if (!format) throw new Error(`this browser can't record ${track} in a format we take`);
    const recorder = new FileRecorder(track, media, format, deps);
    recorder.next();
    return recorder;
  }

  /** Ends the recording and hands over the last file. */
  async stop(): Promise<void> {
    this.finish();
    while (this.pending.size > 0) await Promise.all([...this.pending]);
  }

  private finish(): void {
    this.running = false;
    clearTimeout(this.timer);
    this.end(this.current);
    this.current = null;
  }

  private end(part: Part | null): void {
    if (!part || part.recorder.state === "inactive") return;
    part.endedAtMs = this.deps.time.nowMs();
    part.recorder.stop();
  }

  private rotate(): void {
    if (!this.running) return;
    if (this.media.readyState === "ended") {
      // Unplugged or taken away: what there is has been written, and nothing more will come.
      this.finish();
      return;
    }
    if (this.current?.beganAtMs === null) {
      this.again(LOOK_AGAIN_MS);
      return;
    }
    try {
      this.next();
    } catch (error) {
      this.finish();
      this.deps.onError(error instanceof Error ? error.message : String(error));
    }
  }

  private again(inMs: number): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.rotate(), inMs);
  }

  /** Begins the next file and then ends the one before, so that nothing falls between them. */
  private next(): void {
    const { planner, time } = this.deps;
    const plan = planRotation(time.nowMs(), planner, this.lastSeq);
    const before = this.current;
    // The numbers follow each other as the files do, also when a busy page was late to change.
    const seq = before ? this.lastSeq + 1 : plan.seq;
    this.current = this.record(seq);
    this.lastSeq = seq;
    this.end(before);
    this.again(plan.stopInMs);
  }

  private record(seq: number): Part {
    const rate = this.deps.bitsPerSecond ?? BITS_PER_SECOND[this.track];
    const recorder = new MediaRecorder(new MediaStream([this.media]), {
      mimeType: this.format.recorderMime,
      ...(this.track === "mic" ? { audioBitsPerSecond: rate } : { videoBitsPerSecond: rate }),
    });
    const { time } = this.deps;
    const part: Part = {
      recorder,
      seq,
      askedAtMs: time.nowMs(),
      beganAtMs: null,
      endedAtMs: null,
    };
    const chunks: Blob[] = [];
    recorder.onstart = () => {
      // Chrome also says "start" for the head it writes when a file without a picture is ended.
      if (recorder.state !== "inactive") part.beganAtMs = time.nowMs();
    };
    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    recorder.onerror = () => this.deps.onError(`file ${seq} failed`);
    const written = new Promise<void>((resolve) => {
      recorder.onstop = () => {
        part.endedAtMs ??= time.nowMs();
        void this.deliver(part, chunks).finally(resolve);
      };
    });
    this.pending.add(written);
    void written.then(() => this.pending.delete(written));
    recorder.start();
    return part;
  }

  private async deliver(part: Part, chunks: Blob[]): Promise<void> {
    const { seq, askedAtMs, beganAtMs, endedAtMs } = part;
    // A file that never began has only a head, which nothing can play.
    if (beganAtMs === null || endedAtMs === null || chunks.length === 0) return;
    try {
      const bytes = new Uint8Array(await new Blob(chunks).arrayBuffer());
      const played = await this.deps.lengthMs(bytes).catch(() => null);
      // "Began" is late by what the encoder needed to get going, a second and more for H.264; the
      // pictures of that second are in the file. Counted back from the end, its length says when
      // the first of them was taken.
      const counted = played === null ? beganAtMs : Math.min(beganAtMs, endedAtMs - played);
      const startedAtMs = Math.max(askedAtMs, counted);
      const durationMs = Math.max(1, Math.round(endedAtMs - startedAtMs));
      const { container, codec } = this.format;
      await this.deps.sink({ seq, startedAtMs, durationMs, container, codec }, bytes);
    } catch (error) {
      this.deps.onError(error instanceof Error ? error.message : String(error));
    }
  }
}
