import type { Codec, Container } from "../recording/formats";
import { planRotation, type SegmentPlanner, type ServerTime } from "../recording/timing";

/**
 * Records the shared screen in ten-second files with `MediaRecorder`, as the app's fallback does
 * for the camera (`recording/media-recorder.ts`): the next recorder starts just before the one
 * before it stops, so that every file plays by itself and nothing falls between two.
 */

export interface ScreenFormat {
  container: Container;
  codec: Codec;
  mime: string;
}

const FORMATS: readonly ScreenFormat[] = [
  { container: "webm", codec: "vp8", mime: "video/webm;codecs=vp8" },
  // Safari before 18.4 records nothing else.
  { container: "mp4", codec: "h264", mime: "video/mp4;codecs=avc1" },
];
const BITS_PER_SECOND = 700_000;

export function screenFormat(supported: (mime: string) => boolean): ScreenFormat | null {
  return FORMATS.find((format) => supported(format.mime)) ?? null;
}

export interface ScreenSegment {
  seq: number;
  startedAtMs: number;
  durationMs: number;
  container: Container;
  codec: Codec;
}

export interface ScreenRecorderDeps {
  time: ServerTime;
  planner: SegmentPlanner;
  sink(segment: ScreenSegment, bytes: Uint8Array<ArrayBuffer>): Promise<void>;
  onError(message: string): void;
}

export class ScreenRecorder {
  private current: MediaRecorder | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private lastSeq = -1;
  private running = true;
  private readonly pending = new Set<Promise<void>>();

  private constructor(
    private readonly media: MediaStreamTrack,
    private readonly format: ScreenFormat,
    private readonly deps: ScreenRecorderDeps,
  ) {}

  static start(media: MediaStreamTrack, deps: ScreenRecorderDeps): ScreenRecorder {
    const format = screenFormat((mime) => MediaRecorder.isTypeSupported(mime));
    if (!format) throw new Error("this browser can't record a screen in a format we take");
    const recorder = new ScreenRecorder(media, format, deps);
    recorder.rotate();
    return recorder;
  }

  /** Ends the recording and hands over the last file. */
  async stop(): Promise<void> {
    this.running = false;
    clearTimeout(this.timer);
    if (this.current && this.current.state !== "inactive") this.current.stop();
    this.current = null;
    while (this.pending.size > 0) await Promise.all([...this.pending]);
  }

  private rotate(): void {
    if (!this.running) return;
    const before = this.current;
    const { seq, stopInMs } = planRotation(this.deps.time.nowMs(), this.deps.planner, this.lastSeq);
    this.lastSeq = seq;
    try {
      this.current = this.record(seq);
      this.timer = setTimeout(() => this.rotate(), stopInMs);
    } catch (error) {
      this.running = false;
      this.current = null;
      this.deps.onError(error instanceof Error ? error.message : String(error));
    }
    if (before && before.state !== "inactive") before.stop();
  }

  private record(seq: number): MediaRecorder {
    const recorder = new MediaRecorder(new MediaStream([this.media]), {
      mimeType: this.format.mime,
      videoBitsPerSecond: BITS_PER_SECOND,
    });
    const chunks: Blob[] = [];
    let startedAtMs = this.deps.time.nowMs();
    recorder.onstart = () => {
      startedAtMs = this.deps.time.nowMs();
    };
    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    recorder.onerror = () => this.deps.onError(`the screen's file ${seq} failed`);
    const written = new Promise<void>((resolve) => {
      recorder.onstop = () => {
        const durationMs = Math.max(1, Math.round(this.deps.time.nowMs() - startedAtMs));
        void this.deliver({ seq, startedAtMs, durationMs }, chunks).finally(resolve);
      };
    });
    this.pending.add(written);
    void written.then(() => this.pending.delete(written));
    recorder.start();
    return recorder;
  }

  private async deliver(
    timing: Pick<ScreenSegment, "seq" | "startedAtMs" | "durationMs">,
    chunks: Blob[],
  ): Promise<void> {
    if (chunks.length === 0) return;
    try {
      const bytes = new Uint8Array(await new Blob(chunks).arrayBuffer());
      const { container, codec } = this.format;
      await this.deps.sink({ ...timing, container, codec }, bytes);
    } catch (error) {
      this.deps.onError(error instanceof Error ? error.message : String(error));
    }
  }
}
