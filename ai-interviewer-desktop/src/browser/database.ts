import { type DeviceKey, newDeviceKey, newStoreKey, open, type Sealed, seal } from "./crypto";
import type { EventStore, QueuedEvent } from "./event-queue";
import type { SegmentRecord, SegmentStore } from "./segments";

/**
 * What the page keeps in IndexedDB: the device key, segments that aren't uploaded yet, proctoring
 * events that aren't acknowledged yet, and a few notes. No token is ever here (ADR-0164): the
 * refresh token is in an HttpOnly cookie, the others in memory only.
 */

const NAME = "hirevion-interview";
const VERSION = 1;

function done<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("IndexedDB failed"));
  });
}

function finished(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onabort = () => reject(transaction.error ?? new Error("IndexedDB gave up"));
    transaction.onerror = () => reject(transaction.error ?? new Error("IndexedDB failed"));
  });
}

export async function openDatabase(): Promise<IDBDatabase> {
  const request = indexedDB.open(NAME, VERSION);
  request.onupgradeneeded = () => {
    const database = request.result;
    database.createObjectStore("keys");
    database.createObjectStore("notes");
    const segments = database.createObjectStore("segments", { keyPath: "id" });
    segments.createIndex("interview", "interviewId");
    database.createObjectStore("footage");
    database.createObjectStore("events", { keyPath: ["session", "seq"] });
  };
  return done(request);
}

/** Reads a kept value, or makes and keeps it. Two pages that make one at once keep the first. */
async function kept<T>(database: IDBDatabase, name: string, make: () => Promise<T>): Promise<T> {
  const found = await done<T | undefined>(
    database.transaction("keys").objectStore("keys").get(name),
  );
  if (found) return found;
  const made = await make();
  const transaction = database.transaction("keys", "readwrite");
  const store = transaction.objectStore("keys");
  const other = await done<T | undefined>(store.get(name));
  if (!other) store.put(made, name);
  await finished(transaction);
  return other ?? made;
}

export const deviceKey = (database: IDBDatabase): Promise<DeviceKey> =>
  kept(database, "device", newDeviceKey);

export interface Notes {
  get<T>(name: string): Promise<T | null>;
  put(name: string, value: unknown): Promise<void>;
}

export function databaseNotes(database: IDBDatabase): Notes {
  return {
    async get<T>(name: string) {
      const store = database.transaction("notes").objectStore("notes");
      return (await done<T | undefined>(store.get(name))) ?? null;
    },
    async put(name, value) {
      const transaction = database.transaction("notes", "readwrite");
      transaction.objectStore("notes").put(value, name);
      await finished(transaction);
    },
  };
}

const segmentId = (one: Pick<SegmentRecord, "interviewId" | "track" | "seq">) =>
  `${one.interviewId}/${one.track}/${one.seq}`;

/** The segments: what is known of each in one store, its footage in another, so that listing them
 * never loads any. The footage is encrypted with a key no script can read. */
export async function databaseSegments(database: IDBDatabase): Promise<SegmentStore> {
  const key = await kept(database, "store", newStoreKey);
  const both = ["segments", "footage"];
  const write = async (work: (about: IDBObjectStore, footage: IDBObjectStore) => void) => {
    // `strict`: the browser has put it on the disk before it says it is kept.
    const transaction = database.transaction(both, "readwrite", { durability: "strict" });
    work(transaction.objectStore("segments"), transaction.objectStore("footage"));
    await finished(transaction);
  };
  const footage = (id: string) =>
    done<Sealed | undefined>(database.transaction("footage").objectStore("footage").get(id));
  return {
    async put(record, bytes) {
      const sealed = await seal(key, bytes);
      const id = segmentId(record);
      await write((about, film) => {
        about.add({ ...record, id });
        film.add(sealed, id);
      });
    },
    async list(interviewId) {
      const store = database.transaction("segments").objectStore("segments");
      const rows = await done<(SegmentRecord & { id: string })[]>(
        interviewId === undefined ? store.getAll() : store.index("interview").getAll(interviewId),
      );
      return rows.map(({ id: _id, ...record }) => record);
    },
    async read(record) {
      const sealed = await footage(segmentId(record));
      return sealed ? open(key, sealed) : null;
    },
    async renumber(record, seq) {
      const from = segmentId(record);
      const sealed = await footage(from);
      if (!sealed) return;
      const moved = { ...record, seq };
      const to = segmentId(moved);
      await write((about, film) => {
        about.add({ ...moved, id: to });
        film.add(sealed, to);
        about.delete(from);
        film.delete(from);
      });
    },
    async remove(record) {
      const id = segmentId(record);
      await write((about, film) => {
        about.delete(id);
        film.delete(id);
      });
    },
  };
}

export function databaseEvents(database: IDBDatabase): EventStore {
  const range = (session: string, from = 0, to = Number.MAX_SAFE_INTEGER) =>
    IDBKeyRange.bound([session, from], [session, to]);
  return {
    async add(event) {
      const transaction = database.transaction("events", "readwrite");
      transaction.objectStore("events").put(event);
      await finished(transaction);
    },
    async list(session) {
      const store = database.transaction("events").objectStore("events");
      return done<QueuedEvent[]>(store.getAll(range(session)));
    },
    async forget(session, through) {
      const transaction = database.transaction("events", "readwrite");
      transaction.objectStore("events").delete(range(session, 0, through));
      await finished(transaction);
    },
  };
}
