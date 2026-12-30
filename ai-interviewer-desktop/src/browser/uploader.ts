import { ApiFailure, codeOf } from "./failure";
import type { SegmentRecord, SegmentStore, SegmentTrack } from "./segments";

/**
 * Sends the kept segments, one at a time and the oldest first, by the rules of the desktop's
 * uploader (contract recordings.md): a segment is deleted here only once the server has said it
 * holds the same bytes, and a number is never used for two of them.
 */

export interface UploadSlot {
  segment_id: string;
  upload_url: string;
  headers: Record<string, string>;
}

export interface Listing {
  tracks: Record<string, { acknowledged_through: number | null; missing: number[] }>;
}

export interface UploaderDeps {
  store: SegmentStore;
  /** `POST /recordings/segments`. */
  request(record: SegmentRecord): Promise<UploadSlot>;
  acknowledge(interviewId: string, segmentId: string, sha256: string): Promise<void>;
  listing(interviewId: string): Promise<Listing>;
  send(slot: UploadSlot, bytes: Uint8Array<ArrayBuffer>, signal: AbortSignal): Promise<void>;
  now(): number;
  sleep(ms: number, signal?: AbortSignal): Promise<void>;
  /** The server won't take this track: stop recording it. */
  onTrackRefused(track: SegmentTrack): void;
  /** Something was kept, sent or dropped. */
  onChange(): void;
}

/** The sign-in or the interview is over for this page: nothing more can be sent now. */
const FINAL = new Set([
  "signed-out",
  "refresh-invalid",
  "refresh-reused",
  "refresh-expired",
  "interview-not-found",
  "interview-not-available",
  "interview-expired",
  "interview-other-device",
  "resume-limit-reached",
  "browser-not-allowed",
  "wrong-interview",
]);
/** The segment itself will never be taken. */
const REFUSED = new Set([
  "segment-too-large",
  "segment-too-long",
  "unsupported-format",
  "validation-failed",
  "http-413",
]);
const FIRST_WAIT_MS = 1_000;
const LONGEST_WAIT_MS = 60_000;
const IDLE_MS = 5_000;

interface Retry {
  tries: number;
  notBefore: number;
}

export type UploadStop = "signed-out" | null;

export class SegmentUploader {
  private readonly retries = new Map<string, Retry>();
  private readonly refusedTracks = new Set<string>();
  private running: Promise<void> | null = null;
  private stopping = new AbortController();
  private wake: (() => void) | null = null;
  /** Why nothing more is sent, if so. */
  stopped: UploadStop = null;
  /** Segments the server refused for good: they are said, never passed over. */
  lost = 0;

  constructor(
    private readonly deps: UploaderDeps,
    private readonly interviewId: string,
  ) {}

  start(): void {
    if (this.running) return;
    this.stopping = new AbortController();
    this.stopped = null;
    this.running = this.run(this.stopping.signal).finally(() => {
      this.running = null;
    });
  }

  /** A new segment is there, or the connection is back: don't wait any longer. */
  poke(): void {
    for (const retry of this.retries.values()) retry.notBefore = 0;
    this.wake?.();
  }

  async stop(): Promise<void> {
    this.stopping.abort();
    this.wake?.();
    await this.running;
  }

  async waiting(): Promise<SegmentRecord[]> {
    const kept = await this.deps.store.list(this.interviewId);
    return kept.sort((a, b) => a.startedAtMs - b.startedAtMs || a.seq - b.seq);
  }

  private async run(signal: AbortSignal): Promise<void> {
    while (!signal.aborted && this.stopped === null) {
      const now = this.deps.now();
      const waiting = await this.waiting();
      const due = waiting.find((one) => (this.retries.get(key(one))?.notBefore ?? 0) <= now);
      if (due) {
        await this.step(due, signal);
        continue;
      }
      const soonest = Math.min(
        ...waiting.map((one) => (this.retries.get(key(one))?.notBefore ?? now) - now),
        IDLE_MS,
      );
      await this.pause(Math.max(50, soonest), signal);
    }
  }

  private async pause(ms: number, signal: AbortSignal): Promise<void> {
    await Promise.race([
      this.deps.sleep(ms, signal).catch(() => undefined),
      new Promise<void>((resolve) => {
        this.wake = resolve;
      }),
    ]);
    this.wake = null;
  }

  /** One attempt at one segment. */
  async step(record: SegmentRecord, signal: AbortSignal): Promise<void> {
    try {
      await this.deliver(record, signal);
    } catch (error) {
      if (signal.aborted) return;
      const code = codeOf(error);
      if (FINAL.has(code)) {
        this.stopped = "signed-out";
      } else if (code === "track-not-recorded") {
        await this.refuseTrack(record.track);
      } else if (REFUSED.has(code)) {
        this.lost += 1;
        await this.deps.store.remove(record);
      } else {
        this.later(record, error instanceof ApiFailure ? error.retryAfterMs : null);
      }
    }
    this.deps.onChange();
  }

  private async deliver(record: SegmentRecord, signal: AbortSignal): Promise<void> {
    if (this.refusedTracks.has(record.track)) {
      await this.deps.store.remove(record);
      return;
    }
    let slot: UploadSlot;
    try {
      slot = await this.deps.request(record);
    } catch (error) {
      if (!(error instanceof ApiFailure) || !error.is("segment-acknowledged")) throw error;
      await this.compare(record, String(error.body.segment_id ?? ""));
      return;
    }
    const bytes = await this.deps.store.read(record);
    if (!bytes) return; // Another run of this loop has finished it.
    await this.deps.send(slot, bytes, signal);
    // A mismatch or a missing blob throws, and the segment is uploaded again with a new URL.
    await this.deps.acknowledge(record.interviewId, slot.segment_id, record.sha256);
    await this.finished(record);
  }

  /** The number is taken on the server. It says so without saying by what, so ask. */
  private async compare(record: SegmentRecord, segmentId: string): Promise<void> {
    try {
      await this.deps.acknowledge(record.interviewId, segmentId, record.sha256);
    } catch (error) {
      if (!(error instanceof ApiFailure) || !error.is("hash-mismatch")) throw error;
      // Other footage has the number: this one gets one above every number used.
      const { tracks } = await this.deps.listing(record.interviewId);
      const own = (await this.waiting())
        .filter((one) => one.track === record.track)
        .map((one) => one.seq);
      const highest = Math.max(tracks[record.track]?.acknowledged_through ?? -1, ...own);
      await this.deps.store.renumber(record, highest + 1);
      this.retries.delete(key(record));
      return;
    }
    await this.finished(record);
  }

  private async finished(record: SegmentRecord): Promise<void> {
    await this.deps.store.remove(record);
    this.retries.delete(key(record));
  }

  private async refuseTrack(track: SegmentTrack): Promise<void> {
    this.refusedTracks.add(track);
    for (const one of await this.waiting()) {
      if (one.track === track) await this.finished(one);
    }
    this.deps.onTrackRefused(track);
  }

  private later(record: SegmentRecord, retryAfterMs: number | null): void {
    const tries = (this.retries.get(key(record))?.tries ?? 0) + 1;
    const wait = Math.min(LONGEST_WAIT_MS, FIRST_WAIT_MS * 2 ** (tries - 1));
    this.retries.set(key(record), {
      tries,
      notBefore: this.deps.now() + Math.max(wait, retryAfterMs ?? 0),
    });
  }
}

const key = (one: SegmentRecord) => `${one.track}/${one.seq}`;

/** Whether the server has everything this page recorded, by its own listing. */
export interface Proof {
  complete: boolean;
  /** Recorded here and not acknowledged there, by track. */
  missing: { track: string; seqs: number[] }[];
}

/**
 * The proof that a finished interview has every segment: nothing is left in the page's store, and
 * every number this page recorded is acknowledged in the server's own listing. A number that was
 * skipped was never recorded, so it isn't missing here.
 */
export function proveComplete(
  recorded: ReadonlyMap<string, ReadonlySet<number>>,
  waiting: number,
  listing: Listing,
): Proof {
  const missing: Proof["missing"] = [];
  for (const [track, seqs] of recorded) {
    const there = listing.tracks[track];
    const through = there?.acknowledged_through ?? -1;
    const holes = new Set(there?.missing ?? []);
    const gone = [...seqs].filter((seq) => seq > through || holes.has(seq));
    if (gone.length > 0) missing.push({ track, seqs: gone.sort((a, b) => a - b) });
  }
  return { complete: waiting === 0 && missing.length === 0, missing };
}
