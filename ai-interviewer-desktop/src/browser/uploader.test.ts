import { describe, expect, it } from "vitest";
import { ApiFailure } from "./failure";
import { memorySegments, nextSeq, type SegmentRecord, type SegmentTrack } from "./segments";
import { type Listing, proveComplete, SegmentUploader, type UploaderDeps } from "./uploader";

const INTERVIEW = "ab-1";
const film = (text: string) => new TextEncoder().encode(text);

function segment(
  track: SegmentTrack,
  seq: number,
  over: Partial<SegmentRecord> = {},
): SegmentRecord {
  return {
    interviewId: INTERVIEW,
    track,
    seq,
    startedAtMs: seq * 10_000,
    durationMs: 10_000,
    container: "webm",
    codec: "vp8",
    bytes: 4,
    sha256: `${track}-${seq}`,
    ...over,
  };
}

/** The server as the contract describes it: one file per number, and it says what it holds. */
class Server {
  readonly held = new Map<string, string>();
  readonly slots = new Map<string, { key: string; sha256: string }>();
  readonly order: string[] = [];
  readonly failures: ApiFailure[] = [];

  request = async (one: SegmentRecord) => {
    const failing = this.failures.shift();
    if (failing) throw failing;
    const key = `${one.track}/${one.seq}`;
    if (this.held.has(key)) {
      throw new ApiFailure(409, "segment-acknowledged", null, { segment_id: `id:${key}` });
    }
    this.slots.set(`id:${key}`, { key, sha256: one.sha256 });
    return { segment_id: `id:${key}`, upload_url: `https://storage.test/${key}`, headers: {} };
  };

  acknowledge = async (_: string, id: string, sha256: string) => {
    const key = id.slice(3);
    const held = this.held.get(key);
    if (held !== undefined && held !== sha256) throw new ApiFailure(422, "hash-mismatch");
    this.held.set(key, sha256);
    this.order.push(key);
  };

  listing = async (): Promise<Listing> => {
    const tracks: Listing["tracks"] = {};
    for (const track of ["screen-1", "camera", "mic"]) {
      const seqs = [...this.held.keys()]
        .filter((key) => key.startsWith(`${track}/`))
        .map((key) => Number(key.split("/")[1]));
      const through = seqs.length > 0 ? Math.max(...seqs) : null;
      const missing = Array.from({ length: through ?? 0 }, (_, seq) => seq).filter(
        (seq) => !seqs.includes(seq),
      );
      tracks[track] = { acknowledged_through: through, missing };
    }
    return { tracks };
  };
}

function uploading(server = new Server(), over: Partial<UploaderDeps> = {}) {
  const store = memorySegments();
  const clock = { now: 0 };
  const refused: string[] = [];
  const uploader = new SegmentUploader(
    {
      store,
      request: server.request,
      acknowledge: server.acknowledge,
      listing: server.listing,
      send: async () => undefined,
      now: () => clock.now,
      sleep: () => new Promise((resolve) => setTimeout(resolve, 1)),
      onTrackRefused: (track) => refused.push(track),
      onChange: () => undefined,
      ...over,
    },
    INTERVIEW,
  );
  const step = async (one: SegmentRecord) => uploader.step(one, new AbortController().signal);
  return { server, store, uploader, clock, refused, step };
}

describe("sending the recording", () => {
  it("goes oldest first and deletes a segment only once it is acknowledged", async () => {
    const { store, uploader, server } = uploading();
    await store.put(segment("camera", 2), film("c2"));
    await store.put(segment("mic", 0), film("m0"));
    await store.put(segment("screen-1", 1), film("s1"));
    uploader.start();
    await expect.poll(async () => (await store.list()).length).toBe(0);
    await uploader.stop();
    expect(server.order).toEqual(["mic/0", "screen-1/1", "camera/2"]);
  });

  it("keeps the segment when the answer never came, and waits longer each time", async () => {
    const { store, uploader, clock, server, step } = uploading();
    const one = segment("camera", 0);
    await store.put(one, film("c0"));
    server.failures.push(new ApiFailure(0, "network"), new ApiFailure(503, "http-503"));
    await step(one);
    await step(one);
    expect(await store.list()).toHaveLength(1);
    uploader.start();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(await store.list()).toHaveLength(1); // Two failures: two seconds to wait.
    clock.now = 2_000;
    uploader.poke();
    await expect.poll(async () => (await store.list()).length).toBe(0);
    await uploader.stop();
  });

  it("uploads again what storage lost or garbled", async () => {
    let tries = 0;
    const server = new Server();
    const { store, step } = uploading(server, {
      acknowledge: async (interview, id, sha256) => {
        tries += 1;
        if (tries === 1) throw new ApiFailure(404, "blob-missing");
        if (tries === 2) throw new ApiFailure(422, "hash-mismatch");
        await server.acknowledge(interview, id, sha256);
      },
    });
    const one = segment("mic", 3);
    await store.put(one, film("m3"));
    await step(one);
    await step(one);
    expect(await store.list()).toHaveLength(1);
    await step(one);
    expect(await store.list()).toHaveLength(0);
  });

  it("deletes a segment the server already has, after comparing the bytes", async () => {
    const { store, server, step } = uploading();
    const one = segment("camera", 4);
    server.held.set("camera/4", one.sha256);
    await store.put(one, film("c4"));
    await step(one);
    expect(await store.list()).toHaveLength(0);
  });

  it("gives other footage under a taken number a new one, and loses neither", async () => {
    const { store, server, step } = uploading();
    server.held.set("camera/4", "somebody-else");
    server.held.set("camera/9", "later");
    const one = segment("camera", 4);
    await store.put(one, film("c4"));
    await store.put(segment("camera", 5), film("c5"));
    await step(one);
    expect((await store.list()).map((kept) => kept.seq).sort((a, b) => a - b)).toEqual([5, 10]);
    expect(server.held.get("camera/4")).toBe("somebody-else");
  });

  it("stops recording a track the interview doesn't take", async () => {
    const { store, server, refused, step } = uploading();
    server.failures.push(new ApiFailure(422, "track-not-recorded"));
    await store.put(segment("camera", 0), film("c0"));
    await store.put(segment("camera", 1), film("c1"));
    await store.put(segment("mic", 0), film("m0"));
    await step(segment("camera", 0));
    expect(refused).toEqual(["camera"]);
    expect((await store.list()).map((kept) => kept.track)).toEqual(["mic"]);
  });

  it("keeps everything when the sign-in is gone", async () => {
    const { store, server, uploader } = uploading();
    server.failures.push(new ApiFailure(401, "refresh-invalid"));
    await store.put(segment("mic", 0), film("m0"));
    uploader.start();
    await expect.poll(() => uploader.stopped).toBe("signed-out");
    expect(await store.list()).toHaveLength(1);
  });

  it("says when a segment could never be sent", async () => {
    const { store, server, uploader, step } = uploading();
    server.failures.push(new ApiFailure(413, "segment-too-large"));
    await store.put(segment("mic", 0), film("m0"));
    await step(segment("mic", 0));
    expect(uploader.lost).toBe(1);
    expect(await store.list()).toHaveLength(0);
  });
});

describe("the number a recording starts with", () => {
  it("starts at zero, and goes on after a reload with the gap counted", () => {
    expect(nextSeq(null, null, 0)).toBe(0);
    expect(nextSeq({ seq: 11, atMs: 100_000 }, null, 104_000)).toBe(12);
    expect(nextSeq({ seq: 11, atMs: 100_000 }, null, 135_000)).toBe(15);
  });

  it("never takes a number the server has", () => {
    expect(nextSeq(null, 16, 0)).toBe(17);
    expect(nextSeq({ seq: 3, atMs: 0 }, 16, 1_000)).toBe(17);
  });

  it("isn't led astray by a clock", () => {
    expect(nextSeq({ seq: 5, atMs: 0 }, null, 9e12)).toBe(5 + 1 + 720);
    expect(nextSeq({ seq: 5, atMs: 9e12 }, null, 0)).toBe(6);
  });
});

describe("the proof that everything arrived", () => {
  const recorded = new Map([
    ["camera", new Set([0, 1, 5])],
    ["mic", new Set([0, 1])],
  ]);
  const listing = (camera: number | null, missing: number[] = []): Listing => ({
    tracks: {
      camera: { acknowledged_through: camera, missing },
      mic: { acknowledged_through: 1, missing: [] },
    },
  });

  it("is given by the server's listing, not by an empty store", () => {
    expect(proveComplete(recorded, 0, listing(5, [2, 3, 4]))).toEqual({
      complete: true,
      missing: [],
    });
    expect(proveComplete(recorded, 0, listing(5, [1, 2, 3, 4]))).toEqual({
      complete: false,
      missing: [{ track: "camera", seqs: [1] }],
    });
    expect(proveComplete(recorded, 0, listing(null)).missing).toEqual([
      { track: "camera", seqs: [0, 1, 5] },
    ]);
  });

  it("isn't given while a segment waits here", () => {
    expect(proveComplete(recorded, 1, listing(5, [2, 3, 4])).complete).toBe(false);
  });
});
