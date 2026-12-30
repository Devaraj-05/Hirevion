import { chooseRecorderFormat, type Format, type RecorderFormat } from "../recording/formats";
import { planRotation, type SegmentPlanner, type ServerTime } from "../recording/timing";
import type { SegmentTrack } from "./segments";

/**
 * Records one track in ten-second files with `MediaRecorder`, each of which plays by itself.
 *
 * Every track of an interview in a browser is recorded this way, where the app encodes the camera
 * and the microphone frame by frame: that happens on the page's own thread, and while the page is
 * busy the frames are lost, the sound with them. A `MediaRecorder` goes on by itself.
 *
 * A file goes on until the next one has begun, and nothing falls between two. A recorder begins
 * with its first picture, and for a shared screen that can take a while: a browser sends a picture
 * of it only when something on it changes.
 */

const BITS_PER_SECOND: Record<SegmentTrack, number> = {
  "screen-1": 700_000,
  camera: 1_000_000,
  mic: 32_000,
};

export function fileFormat(
  track: SegmentTrack,
  supported: (mime: string) => boolean,
): RecorderFormat | null {
  return chooseRecorderFormat(track === "mic" ? "mic" : "camera", supported);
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
  sink(file: RecordedFile, bytes: Uint8Array<ArrayBuffer>): Promise<void>;
  onError(message: string): void;
}

/** A file that waits for the next one's first picture ends here at the latest: the server takes a
 * track that sends nothing for 20 seconds for one that has stopped. */
const LONGEST_MS = 15_000;
const LOOK_AGAIN_MS = 500;

interface Part {
  recorder: MediaRecorder;
  seq: number;
  /** When it began, with its first picture or sound; null until then. */
  startedAtMs: number | null;
}

export class FileRecorder {
  /** The file being recorded, and the one that will follow once it has begun. */
  private current: Part | null = null;
  private next: Part | null = null;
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
    recorder.begin();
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
    this.end(this.next);
    this.current = null;
    this.next = null;
  }

  private end(part: Part | null): void {
    if (part && part.recorder.state !== "inactive") part.recorder.stop();
  }

  private rotate(): void {
    if (!this.running) return;
    if (this.media.readyState === "ended") {
      // Unplugged or taken away: what there is has been written, and nothing more will come.
      this.finish();
      return;
    }
    if (!this.next) {
      try {
        this.begin();
      } catch (error) {
        this.finish();
        this.deps.onError(error instanceof Error ? error.message : String(error));
      }
      return;
    }
    const now = this.deps.time.nowMs();
    if (now - (this.current?.startedAtMs ?? now) >= LONGEST_MS) {
      this.end(this.current);
      this.current = null;
    }
    this.again(LOOK_AGAIN_MS);
  }

  /** Opens the next file, which takes over once it has begun. */
  private begin(): void {
    const { seq } = planRotation(this.deps.time.nowMs(), this.deps.planner, this.lastSeq);
    // The numbers follow each other while the files do; only a hole skips some.
    this.lastSeq = this.current ? this.lastSeq + 1 : seq;
    this.next = this.record(this.lastSeq);
    this.again(LOOK_AGAIN_MS);
  }

  private again(inMs: number): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.rotate(), inMs);
  }

  /** The new file has begun: now the one before may end. */
  private follow(part: Part): void {
    // Chrome also says "start" for the head it writes when a file without a picture is stopped.
    if (part.recorder.state === "inactive") return;
    const now = this.deps.time.nowMs();
    part.startedAtMs = now;
    if (this.next !== part) return;
    if (!this.current) {
      // After a hole, the numbers tell how long it was.
      part.seq = Math.max(part.seq, this.deps.planner.seqFor(now));
      this.lastSeq = part.seq;
    }
    this.end(this.current);
    this.current = part;
    this.next = null;
    this.again(planRotation(now, this.deps.planner, this.lastSeq).stopInMs);
  }

  private record(seq: number): Part {
    const rate = this.deps.bitsPerSecond ?? BITS_PER_SECOND[this.track];
    const recorder = new MediaRecorder(new MediaStream([this.media]), {
      mimeType: this.format.recorderMime,
      ...(this.track === "mic" ? { audioBitsPerSecond: rate } : { videoBitsPerSecond: rate }),
    });
    const part: Part = { recorder, seq, startedAtMs: null };
    const chunks: Blob[] = [];
    recorder.onstart = () => this.follow(part);
    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    recorder.onerror = () => this.deps.onError(`file ${seq} failed`);
    const written = new Promise<void>((resolve) => {
      recorder.onstop = () => {
        void this.deliver(part, chunks).finally(resolve);
      };
    });
    this.pending.add(written);
    void written.then(() => this.pending.delete(written));
    recorder.start();
    return part;
  }

  private async deliver({ seq, startedAtMs }: Part, chunks: Blob[]): Promise<void> {
    // A file that never began has only a head, which nothing can play.
    if (startedAtMs === null || chunks.length === 0) return;
    const durationMs = Math.max(1, Math.round(this.deps.time.nowMs() - startedAtMs));
    try {
      const bytes = new Uint8Array(await new Blob(chunks).arrayBuffer());
      const { container, codec } = this.format;
      await this.deps.sink({ seq, startedAtMs, durationMs, container, codec }, bytes);
    } catch (error) {
      this.deps.onError(error instanceof Error ? error.message : String(error));
    }
  }
}
