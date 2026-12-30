import { SERVICES_EVENTS } from "../native/commands";
import type { RecordingClock } from "../recording/native";
import { SegmentPlanner, ServerTime } from "../recording/timing";
import { type BlobDeps, sendBlob } from "./blob";
import { type Bus, Watched } from "./bus";
import { hex, sha256 } from "./crypto";
import type { Notes } from "./database";
import { failure } from "./failure";
import { fileLengthMs } from "./file-length";
import { FileRecorder } from "./file-recorder";
import type { ScreenShare } from "./screen-share";
import {
  type LastUsed,
  nextSeq,
  type SegmentRecord,
  type SegmentStore,
  type SegmentTrack,
} from "./segments";
import type { BrowserSession } from "./session";
import {
  type Listing,
  type Proof,
  proveComplete,
  SegmentUploader,
  type UploadSlot,
} from "./uploader";

/** What the page shows of the upload once the interview is over (`ui/upload-bar.tsx`). */
export interface UploadProgress {
  /** `done` only when the server's own listing has every segment recorded here. */
  phase: "idle" | "sending" | "checking" | "done" | "incomplete" | "signed-out";
  left: number;
}

export interface RecordingDeps {
  session: BrowserSession;
  store: SegmentStore;
  notes: Notes;
  blob: Omit<BlobDeps, "limitKbps">;
  bus: Bus;
  share: ScreenShare;
}

/** What the recordings may upload while the interview's voice needs the line (Q136). */
const DEFAULT_KBPS = 2_210;
const FLOOR_KBPS = 32;
const LOOK_AGAIN_MS = 1_000;

/** Every number an interview's tracks used on this computer: a reload must not forget them. */
type Used = Partial<Record<SegmentTrack, { seqs: number[]; atMs: number }>>;

const lastOf = (used: Used[SegmentTrack]): LastUsed | null =>
  used && used.seqs.length > 0 ? { seq: Math.max(...used.seqs), atMs: used.atMs } : null;

export class Recordings {
  readonly progress = new Watched<UploadProgress>({ phase: "idle", left: 0 });
  private readonly uploaders = new Map<string, SegmentUploader>();
  private readonly used = new Map<string, Used>();
  private limit: number | null = null;
  private wanted: number | null = DEFAULT_KBPS;
  private running: { interviewId: string; listing: Listing; screen: boolean } | null = null;
  private screen: FileRecorder | null = null;
  /** Notes are written one after another. */
  private noting: Promise<unknown> = Promise.resolve();

  constructor(private readonly deps: RecordingDeps) {}

  /** The interview begins, or goes on after a reload. */
  async start(interviewId: string, screen: boolean): Promise<void> {
    const listing = await this.list(interviewId);
    await this.load(interviewId);
    this.running = { interviewId, listing, screen };
    this.limit = this.wanted;
    this.progress.set({ phase: "idle", left: 0 });
    this.uploader(interviewId).start();
  }

  get recordsScreen(): boolean {
    return this.screen !== null;
  }

  setLimit(kbps: number | null): void {
    this.wanted = kbps === null ? null : Math.max(FLOOR_KBPS, kbps);
    if (this.running) this.limit = this.wanted;
  }

  /** The number the camera and the microphone begin with, and the server's clock. */
  async clock(): Promise<RecordingClock> {
    return {
      server_offset_ms: this.deps.session.api.serverOffsetMs,
      first_seq: this.running ? this.next(["camera", "mic"]) : 0,
    };
  }

  private next(tracks: SegmentTrack[]): number {
    const run = this.running;
    if (!run) return 0;
    const used = this.used.get(run.interviewId) ?? {};
    const now = this.deps.session.api.nowMs();
    return Math.max(
      ...tracks.map((track) =>
        nextSeq(lastOf(used[track]), run.listing.tracks[track]?.acknowledged_through ?? null, now),
      ),
    );
  }

  /** Begins with the shared screen; again after the sharing had stopped. */
  async startScreen(): Promise<boolean> {
    const run = this.running;
    const shared = this.deps.share.current;
    if (!run?.screen || !shared) return false;
    await this.stopScreen();
    const time = ServerTime.fromPerformance(this.deps.session.api.serverOffsetMs);
    try {
      this.screen = FileRecorder.start("screen-1", shared.track, {
        time,
        planner: new SegmentPlanner(time.nowMs(), undefined, this.next(["screen-1"])),
        lengthMs: fileLengthMs,
        sink: async (segment, bytes) => {
          await this.keep({ ...segment, track: "screen-1" }, bytes);
        },
        onError: (message) => console.warn("recording: the screen", message),
      });
    } catch (error) {
      console.warn("recording: the screen", error);
      return false;
    }
    return true;
  }

  async stopScreen(): Promise<void> {
    const before = this.screen;
    this.screen = null;
    await before?.stop();
  }

  /** Keeps a finished segment on this computer, then sends it. */
  async keep(
    segment: Omit<SegmentRecord, "interviewId" | "bytes" | "sha256">,
    bytes: Uint8Array<ArrayBuffer>,
  ): Promise<SegmentRecord> {
    const run = this.running;
    if (!run) throw failure("not-recording");
    const record: SegmentRecord = {
      ...segment,
      interviewId: run.interviewId,
      startedAtMs: Math.round(segment.startedAtMs),
      bytes: bytes.length,
      sha256: hex(await sha256(bytes)),
    };
    try {
      await this.deps.store.put(record, bytes);
    } catch (error) {
      throw failure("storage-failed", error instanceof Error ? error.message : null);
    }
    await this.note(record.interviewId, (used) => {
      const track = used[record.track] ?? { seqs: [], atMs: 0 };
      track.seqs.push(record.seq);
      track.atMs = Math.max(track.atMs, record.startedAtMs);
      used[record.track] = track;
    });
    this.uploader(record.interviewId).poke();
    return record;
  }

  /**
   * The interview is over: the rest goes up as fast as it can, and then the server's own listing
   * is asked whether it has everything. Runs on by itself; `progress` tells.
   */
  async finish(): Promise<void> {
    const run = this.running;
    if (!run) return;
    await this.stopScreen();
    this.running = null;
    this.limit = null;
    void this.drain(run.interviewId, true);
  }

  /** Sends what an earlier visit left behind (a closed page, a crash). */
  async resumePending(): Promise<void> {
    const left = new Set((await this.deps.store.list()).map((one) => one.interviewId));
    for (const interviewId of left) {
      if (this.running?.interviewId === interviewId) continue;
      await this.load(interviewId);
      void this.drain(interviewId, false);
    }
  }

  /** How many segments wait on this computer, of every interview. */
  async left(): Promise<number> {
    return (await this.deps.store.list()).length;
  }

  private async drain(interviewId: string, shown: boolean): Promise<void> {
    const uploader = this.uploader(interviewId);
    uploader.start();
    uploader.poke();
    const show = (progress: UploadProgress) => {
      if (shown) this.progress.set(progress);
    };
    for (;;) {
      const waiting = await uploader.waiting();
      show({ phase: waiting.length > 0 ? "sending" : "checking", left: waiting.length });
      if (this.running?.interviewId === interviewId) return; // It goes on: nothing to finish.
      if (uploader.stopped !== null) {
        show({ phase: "signed-out", left: waiting.length });
        return;
      }
      if (waiting.length === 0) {
        const proof = await this.prove(interviewId).catch(() => null);
        if (proof && this.running?.interviewId !== interviewId) {
          await uploader.stop();
          this.uploaders.delete(interviewId);
          if (!proof.complete) console.warn("recording: the server misses", proof.missing);
          show({ phase: proof.complete ? "done" : "incomplete", left: 0 });
          return;
        }
      }
      await this.deps.blob.sleep(LOOK_AGAIN_MS);
    }
  }

  /** Whether the server has every segment that was recorded here (contract recordings.md). */
  async prove(interviewId: string): Promise<Proof> {
    const used = this.used.get(interviewId) ?? {};
    const recorded = new Map(
      Object.entries(used).map(([track, one]) => [track, new Set(one?.seqs ?? [])]),
    );
    const waiting = await this.deps.store.list(interviewId);
    return proveComplete(recorded, waiting.length, await this.list(interviewId));
  }

  private list(interviewId: string): Promise<Listing> {
    return this.deps.session.forInterview<Listing>(
      interviewId,
      "GET",
      `recordings/interviews/${interviewId}/segments`,
    );
  }

  private async load(interviewId: string): Promise<void> {
    if (this.used.has(interviewId)) return;
    this.used.set(interviewId, (await this.deps.notes.get<Used>(`used:${interviewId}`)) ?? {});
  }

  private note(interviewId: string, change: (used: Used) => void): Promise<void> {
    const written = this.noting.then(async () => {
      await this.load(interviewId);
      const used = this.used.get(interviewId) ?? {};
      change(used);
      await this.deps.notes.put(`used:${interviewId}`, used);
    });
    this.noting = written.catch(() => undefined);
    return written;
  }

  private uploader(interviewId: string): SegmentUploader {
    const known = this.uploaders.get(interviewId);
    if (known) return known;
    const { session, store, blob } = this.deps;
    // The same store, but a changed number is changed in what we say was recorded, too.
    const counted: SegmentStore = {
      ...store,
      renumber: async (record, seq) => {
        await store.renumber(record, seq);
        await this.note(interviewId, (used) => {
          const track = used[record.track];
          if (track) track.seqs = track.seqs.map((one) => (one === record.seq ? seq : one));
        });
      },
    };
    const made = new SegmentUploader(
      {
        store: counted,
        request: (one) =>
          session.forInterview<UploadSlot>(interviewId, "POST", "recordings/segments", {
            body: {
              interview_id: interviewId,
              track: one.track,
              seq: one.seq,
              started_at: new Date(one.startedAtMs).toISOString(),
              duration_ms: one.durationMs,
              bytes: one.bytes,
              sha256: one.sha256,
              container: one.container,
              codec: one.codec,
            },
          }),
        acknowledge: async (_, segmentId, hash) => {
          await session.forInterview(interviewId, "POST", `recordings/segments/${segmentId}/ack`, {
            body: { sha256: hash },
          });
        },
        listing: () => this.list(interviewId),
        send: (slot, bytes, signal) =>
          sendBlob(
            { ...blob, limitKbps: () => this.limit },
            slot.upload_url,
            slot.headers,
            bytes,
            signal,
          ),
        now: blob.now,
        sleep: blob.sleep,
        onTrackRefused: (track) => {
          void this.note(interviewId, (used) => {
            delete used[track];
          });
          if (track === "screen-1") void this.stopScreen();
          else this.deps.bus.emit(SERVICES_EVENTS.trackRefused, track);
        },
        onChange: () => undefined,
      },
      interviewId,
    );
    this.uploaders.set(interviewId, made);
    return made;
  }
}
