import { afterEach, describe, expect, it, vi } from "vitest";
import { pieceBytes, sendBlob } from "./blob";
import { computerChecks, SURFACE_UNKNOWN, screenCheck } from "./checks";
import { hex } from "./crypto";
import { type EventDraft, EventUploader, memoryEvents, type ProctorPolicy } from "./event-queue";
import { ApiFailure } from "./failure";
import { FocusWatch } from "./focus-watch";
import { measureUpload } from "./network-upload";
import { ScreenShare } from "./screen-share";
import { browserName, isPhone, type Surroundings, supportOf, systemName } from "./support";

const UA = {
  chromeMac:
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
  edge: "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0",
  firefox: "Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0",
  safari:
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15",
  android:
    "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36",
};

describe("which browsers can hold an interview", () => {
  const all = {
    camera: true,
    screen: true,
    recording: true,
    call: true,
    storage: true,
    keys: true,
    cookies: true,
    current: true,
  };
  const about = (over: Partial<Surroundings> = {}): Surroundings => ({
    secure: true,
    userAgent: UA.firefox,
    mobile: null,
    touchPoints: 0,
    has: all,
    ...over,
  });

  it("goes by what the browser can do, and names what it can't", () => {
    expect(supportOf(about())).toEqual({ refusal: null, missing: [] });
    expect(supportOf(about({ has: { ...all, screen: false, current: false } }))).toEqual({
      refusal: "missing",
      missing: ["screen", "current"],
    });
    expect(supportOf(about({ secure: false })).refusal).toBe("insecure");
  });

  it("offers no phone and no tablet, also one that says it is a Mac", () => {
    expect(isPhone(about({ userAgent: UA.android }))).toBe(true);
    expect(isPhone(about({ mobile: true }))).toBe(true);
    expect(isPhone(about({ userAgent: UA.safari, touchPoints: 5 }))).toBe(true);
    expect(isPhone(about({ userAgent: UA.safari }))).toBe(false);
    // A Linux or Windows laptop with a touch screen is a computer.
    expect(isPhone(about({ touchPoints: 10 }))).toBe(false);
  });

  it("names the browser and the system for people", () => {
    expect([UA.chromeMac, UA.edge, UA.firefox, UA.safari].map(browserName)).toEqual([
      "Chrome 143",
      "Edge 143",
      "Firefox 146",
      "Safari 17",
    ]);
    expect([UA.chromeMac, UA.edge].map(systemName)).toEqual(["macOS", "Linux"]);
  });
});

describe("the computer's checks", () => {
  const known = { os: "Linux", extended: false, cores: 8, memoryGb: 8, roomBytes: 9e9 };
  const status = (computer: typeof known | Parameters<typeof computerChecks>[0]) =>
    Object.fromEntries(computerChecks(computer).map((one) => [one.check, one.status]));

  it("never passes what the browser doesn't tell", () => {
    expect(
      status({ os: "Linux", extended: null, cores: null, memoryGb: null, roomBytes: null }),
    ).toEqual({
      os: "pass",
      displays: "skipped",
      cpu: "skipped",
      memory: "skipped",
      disk: "skipped",
    });
    expect(status(known)).toMatchObject({ displays: "pass", cpu: "pass", disk: "pass" });
  });

  it("fails a second screen, and a browser without room for the recording", () => {
    expect(status({ ...known, extended: true }).displays).toBe("fail");
    expect(status({ ...known, roomBytes: 50_000_000 }).disk).toBe("fail");
  });
});

class Track extends EventTarget {
  readyState = "live";
  contentHint = "";
  constructor(private readonly settings: MediaTrackSettings) {
    super();
  }
  getSettings = () => this.settings;
  stop = () => {
    this.readyState = "ended";
  };
  end() {
    this.readyState = "ended";
    this.dispatchEvent(new Event("ended"));
  }
}
const streamOf = (track: Track) =>
  ({ getVideoTracks: () => [track], getTracks: () => [track] }) as unknown as MediaStream;

describe("sharing the screen", () => {
  it("takes the whole screen and nothing less", async () => {
    const tab = new Track({ displaySurface: "browser" });
    const whole = new Track({ displaySurface: "monitor", width: 1920, height: 1080 });
    const answers = [streamOf(tab), streamOf(whole)];
    const share = new ScreenShare(async () => answers.shift() as MediaStream);
    const checked = screenCheck(share);
    expect(share.asking.get()).toMatchObject({ again: false, needed: false, problem: null });
    await share.choose();
    expect(share.asking.get()?.problem).toBe("part");
    expect(tab.readyState).toBe("ended");
    await share.choose();
    await expect(checked).resolves.toMatchObject({ status: "pass", value: "1920x1080" });
    expect(share.asking.get()).toBeNull();
    // Kept for the interview: nobody is asked twice.
    await expect(share.want()).resolves.toMatchObject({ surface: "monitor" });
  });

  it("says when the browser doesn't tell what is shared", async () => {
    const share = new ScreenShare(async () => streamOf(new Track({})));
    const checked = screenCheck(share);
    await share.choose();
    await expect(checked).resolves.toMatchObject({ status: "pass", value: SURFACE_UNKNOWN });
  });

  it("fails the check on not now, which the interview itself doesn't offer", async () => {
    const share = new ScreenShare(async () => {
      throw new DOMException("no", "NotAllowedError");
    });
    const checked = screenCheck(share);
    await share.choose();
    expect(share.asking.get()?.problem).toBe("refused");
    share.notNow();
    await expect(checked).resolves.toMatchObject({ status: "fail" });
    void share.want({ again: true, needed: true });
    share.notNow();
    expect(share.asking.get()).not.toBeNull();
  });

  it("tells when the candidate stops sharing, and not when we do", async () => {
    const tracks = [new Track({}), new Track({})];
    const [first, second] = tracks as [Track, Track];
    const share = new ScreenShare(async () => streamOf(tracks.shift() as Track));
    const stopped = vi.fn();
    share.onStopped = stopped;
    void share.want();
    await share.choose();
    first.end();
    expect(stopped).toHaveBeenCalledTimes(1);
    expect(share.current).toBeNull();
    void share.want();
    await share.choose();
    share.release();
    second.end();
    expect(stopped).toHaveBeenCalledTimes(1);
  });
});

describe("whether the candidate is on the page", () => {
  it("doesn't report a short look elsewhere", () => {
    const watch = new FocusWatch();
    expect(watch.changed("away", 0)).toEqual([]);
    expect(watch.changed("here", 2_900)).toEqual([]);
  });

  it("reports a long one in chunks that add up", () => {
    const watch = new FocusWatch();
    watch.changed("hidden", 0);
    const all = [...watch.tick(5_000), ...watch.tick(10_000), ...watch.tick(15_000)];
    all.push(...watch.changed("here", 17_000));
    expect(all.map((one) => [one.event, one.duration_ms, one.details?.ongoing])).toEqual([
      ["WINDOW_MINIMIZED", 10_000, true],
      ["WINDOW_MINIMIZED", 7_000, false],
    ]);
    expect(all[1]?.started_at).toBe("1970-01-01T00:00:10.000Z");
  });

  it("follows the interview's own threshold, and closes at the end", () => {
    const watch = new FocusWatch({ APPLICATION_FOCUS_CHANGE: { warn_after_ms: 1_000 } });
    watch.changed("away", 0);
    const [event] = watch.finish(1_500);
    expect(event).toMatchObject({ event: "APPLICATION_FOCUS_CHANGE", source: "native" });
    // A page can't know what was opened instead, and doesn't pretend to.
    expect(event?.details).toMatchObject({ new_app: null, seen_by: "browser" });
  });
});

describe("the proctoring queue", () => {
  const policy = (over: Partial<ProctorPolicy> = {}): ProctorPolicy => ({
    proctor_session_id: "p",
    thresholds: {},
    single_display: false,
    heartbeat_seconds: 5,
    batch_max_events: 2,
    accommodations: [],
    acked_through: 0,
    ...over,
  });
  const draft = (event: string): EventDraft => ({
    event,
    source: "native",
    started_at: "2026-12-23T10:00:00Z",
  });
  const deps = (send: (events: { seq: number }[]) => Promise<{ acked_through: number }>) => ({
    store: memoryEvents(),
    send,
    beat: async () => ({ missing: [] }),
    health: () => ({
      camera: "on" as const,
      mic: "on" as const,
      screen: "capturing" as const,
      third_eye: "not_required",
      displays: 1,
    }),
    onSnapshot: () => undefined,
    sleep: (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)),
  });

  it("numbers without gaps, in batches, and forgets only what arrived", async () => {
    const seen: number[][] = [];
    let online = false;
    const world = deps(async (events) => {
      if (!online) throw new ApiFailure(0, "network");
      seen.push(events.map((one) => one.seq));
      return { acked_through: events.at(-1)?.seq ?? 0 };
    });
    const uploader = await EventUploader.open(world, policy());
    await Promise.all(["A", "B", "C"].map((name) => uploader.append(draft(name))));
    expect(await uploader.flush()).toBe(false);
    expect((await world.store.list("p")).map((one) => one.seq)).toEqual([1, 2, 3]);
    online = true;
    expect(await uploader.stop(1_000)).toBe(true);
    expect(seen).toEqual([[1, 2], [3]]);
  });

  it("still sends the last events when the server has ended the interview", async () => {
    vi.useFakeTimers();
    try {
      const arrived: number[] = [];
      let beats = 0;
      let taken = true;
      const world = {
        ...deps(async (events) => {
          if (!taken) throw new ApiFailure(409, "proctor-session-closed");
          arrived.push(...events.map((one) => one.seq));
          return { acked_through: events.at(-1)?.seq ?? 0 };
        }),
        beat: async () => {
          beats += 1;
          throw new ApiFailure(409, "proctor-session-closed");
        },
      };
      const uploader = await EventUploader.open(world, policy());
      uploader.run();
      await vi.advanceTimersByTimeAsync(12_000);
      expect(beats).toBe(1);
      await uploader.append(draft("FACE_ABSENT"));
      await vi.advanceTimersByTimeAsync(0);
      expect(arrived).toEqual([1]);
      // Ten minutes later it takes none, and they stay here.
      taken = false;
      await uploader.append(draft("FACE_ABSENT"));
      await vi.advanceTimersByTimeAsync(0);
      expect(uploader.closed).toBe(true);
      expect((await world.store.list("p")).map((one) => one.seq)).toEqual([2]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("goes on after a reload, never using a number twice", async () => {
    const world = deps(async () => {
      throw new ApiFailure(0, "network");
    });
    const before = await EventUploader.open(world, policy({ acked_through: 7 }));
    await before.append(draft("A"));
    const after = await EventUploader.open(world, policy({ acked_through: 7 }));
    await after.append(draft("B"));
    expect((await world.store.list("p")).map((one) => one.seq)).toEqual([8, 9]);
  });
});

describe("sending a file at the voice's pace", () => {
  afterEach(() => vi.restoreAllMocks());
  const URL_ = "https://storage.test/box/file?sig=a%2Bb";
  function storage() {
    const puts: { url: URL; body: BodyInit | null | undefined; headers: Headers }[] = [];
    const slept: number[] = [];
    const clock = { now: 0 };
    return {
      puts,
      slept,
      clock,
      deps: (limit: number | null) => ({
        fetch: (async (url: RequestInfo | URL, init?: RequestInit) => {
          puts.push({
            url: new URL(String(url)),
            body: init?.body,
            headers: new Headers(init?.headers),
          });
          clock.now += 10;
          return new Response(null, { status: 201 });
        }) as typeof fetch,
        now: () => clock.now,
        sleep: async (ms: number) => {
          slept.push(ms);
          clock.now += ms;
        },
        limitKbps: () => limit,
      }),
    };
  }
  const headers = { "x-ms-blob-type": "BlockBlob", "Content-Type": "video/webm" };

  it("sends one piece when nothing needs the line", async () => {
    const { puts, slept, deps } = storage();
    await sendBlob(deps(null), URL_, headers, new Uint8Array(500_000));
    expect(puts).toHaveLength(1);
    expect(puts[0]?.headers.get("x-ms-blob-type")).toBe("BlockBlob");
    expect(slept).toEqual([]);
  });

  it("keeps to the limit, whatever the line could do", async () => {
    const { puts, clock, deps } = storage();
    const bytes = new Uint8Array(500_000).map((_, index) => index % 251);
    await sendBlob(deps(2_000), URL_, headers, bytes);
    // 4,000 kilobits at 2,000 a second: two seconds, less the pause the last piece needs none of.
    expect(clock.now).toBeGreaterThan(1_700);
    expect(clock.now).toBeLessThan(2_100);
    const blocks = puts.filter((put) => put.url.searchParams.get("comp") === "block");
    const sent = await new Blob(blocks.map((put) => put.body as BlobPart)).arrayBuffer();
    const hash = async (data: BufferSource) =>
      hex(new Uint8Array(await crypto.subtle.digest("SHA-256", data)));
    expect(await hash(sent)).toBe(await hash(bytes));
    expect(blocks.every((put) => put.url.searchParams.get("sig") === "a+b")).toBe(true);
    const list = puts.at(-1);
    expect(list?.url.searchParams.get("comp")).toBe("blocklist");
    expect(list?.headers.get("x-ms-blob-content-type")).toBe("video/webm");
    const ids = [...String(list?.body).matchAll(/<Latest>([^<]+)<\/Latest>/g)].map((m) => m[1]);
    expect(ids).toEqual(blocks.map((put) => put.url.searchParams.get("blockid")));
  });

  it("sends a quarter of a second at a time, and no crumbs", () => {
    expect(pieceBytes(2_000)).toBe(62_500);
    expect(pieceBytes(1)).toBe(16 * 1024);
  });
});

describe("the upload's speed", () => {
  it("grows the piece until the line has said enough", async () => {
    const clock = { now: 0 };
    const sizes: number[] = [];
    const speed = await measureUpload(
      20,
      () => clock.now,
      async (bytes) => {
        sizes.push(bytes.length);
        clock.now += 20 + (bytes.length * 8) / 8_000; // 8 Mbit/s and a 20 ms round trip
        return true;
      },
    );
    expect(sizes[0]).toBe(65_536);
    expect(sizes.length).toBeGreaterThan(1);
    expect(speed.mbps).toBeCloseTo(8, 0);
  });

  it("takes a piece that never arrived for the answer", async () => {
    const clock = { now: 0 };
    const speed = await measureUpload(
      0,
      () => clock.now,
      async () => {
        clock.now += 6_000;
        return false;
      },
    );
    expect(speed).toMatchObject({ bytes: 65_536, elapsed_ms: 6_000 });
    expect(speed.mbps).toBeLessThan(0.1);
  });
});
