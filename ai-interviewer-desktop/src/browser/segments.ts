import type { Codec, Container } from "../recording/formats";

/** One screen; a browser shares one at a time. */
export type SegmentTrack = "screen-1" | "camera" | "mic";
export const SEGMENT_TRACKS: readonly SegmentTrack[] = ["screen-1", "camera", "mic"];

/** What is known of a segment that waits in the page's store, without its footage. */
export interface SegmentRecord {
  interviewId: string;
  track: SegmentTrack;
  seq: number;
  /** The first sample, in the server's milliseconds. */
  startedAtMs: number;
  durationMs: number;
  container: Container;
  codec: Codec;
  bytes: number;
  sha256: string;
}

/** Where finished segments wait until the server has them. */
export interface SegmentStore {
  /** Keeps a new segment; rejects when its number is taken. */
  put(record: SegmentRecord, bytes: Uint8Array<ArrayBuffer>): Promise<void>;
  list(interviewId?: string): Promise<SegmentRecord[]>;
  read(record: SegmentRecord): Promise<Uint8Array<ArrayBuffer> | null>;
  /** Gives a kept segment another number. */
  renumber(record: SegmentRecord, seq: number): Promise<void>;
  remove(record: SegmentRecord): Promise<void>;
}

/** The highest number a track used on this computer, and when. */
export interface LastUsed {
  seq: number;
  atMs: number;
}

const WINDOW_MS = 10_000;
/** Two hours of windows: a wrong clock never uses up the server's 10,000 numbers. */
const MOST_SKIPPED = 720;

/**
 * The number a recording starts with (contract recordings.md, "Numbering when a recording starts
 * again"): after every number used before, one further for each ten-second window that passed, so
 * the gap can be seen; never a number the server already has.
 */
export function nextSeq(
  used: LastUsed | null,
  acknowledgedThrough: number | null,
  nowMs: number,
): number {
  const passed = used ? Math.floor(Math.max(0, nowMs - used.atMs) / WINDOW_MS) : 0;
  const local = used ? used.seq + 1 + Math.min(passed, MOST_SKIPPED) : 0;
  return Math.max(local, (acknowledgedThrough ?? -1) + 1);
}

/** For tests, and nothing else: the page's own store is `databaseSegments`. */
export function memorySegments(): SegmentStore {
  const kept = new Map<string, { record: SegmentRecord; bytes: Uint8Array<ArrayBuffer> }>();
  const id = (one: SegmentRecord) => `${one.interviewId}/${one.track}/${one.seq}`;
  return {
    async put(record, bytes) {
      if (kept.has(id(record))) throw new Error(`${id(record)} is kept already`);
      kept.set(id(record), { record, bytes });
    },
    list: async (interviewId) =>
      [...kept.values()]
        .map((one) => one.record)
        .filter((one) => interviewId === undefined || one.interviewId === interviewId),
    read: async (record) => kept.get(id(record))?.bytes ?? null,
    async renumber(record, seq) {
      const found = kept.get(id(record));
      if (!found) return;
      const moved = { ...record, seq };
      if (kept.has(id(moved))) throw new Error(`${id(moved)} is kept already`);
      kept.delete(id(record));
      kept.set(id(moved), { record: moved, bytes: found.bytes });
    },
    async remove(record) {
      kept.delete(id(record));
    },
  };
}
