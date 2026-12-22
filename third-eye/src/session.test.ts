import { describe, expect, it } from "vitest";
import { PairingError } from "./api";
import {
  type CameraTrack,
  type Credentials,
  type EyeDeps,
  EyeSession,
  type EyeState,
  type RoomLike,
} from "./session";

class FakeRoom implements RoomLike {
  connected = true;
  published: CameraTrack | null = null;
  unpublished = 0;
  private onDrop: (() => void) | null = null;
  private onLinked: ((up: boolean) => void) | null = null;
  async publishCamera(track: CameraTrack) {
    this.published = track;
  }
  async unpublishCamera() {
    this.published = null;
    this.unpublished += 1;
  }
  async disconnect() {
    this.connected = false;
  }
  onDisconnected(handler: () => void) {
    this.onDrop = handler;
  }
  onLink(handler: (up: boolean) => void) {
    this.onLinked = handler;
  }
  drop() {
    this.connected = false;
    this.onDrop?.();
  }
  /** LiveKit notices a shaky connection (`false`) and mends it itself (`true`). */
  link(up: boolean) {
    this.connected = up;
    this.onLinked?.(up);
  }
}

class FakeCamera implements CameraTrack {
  stopped = false;
  private lost: (() => void) | null = null;
  stop() {
    this.stopped = true;
  }
  onLost(handler: () => void) {
    this.lost = handler;
  }
  /** The phone takes the camera away: a call, or another app. */
  take() {
    this.lost?.();
  }
}

const cameraError = (name: string) => Object.assign(new Error(name), { name });
/** Lets promises that are ready run, as far as they get. */
const settle = async () => {
  for (let i = 0; i < 20; i += 1) await Promise.resolve();
};

function harness(
  overrides: Partial<EyeDeps> = {},
  first: Credentials | null = { url: "wss://eye", token: "t0" },
) {
  const log: string[] = [];
  const rooms: FakeRoom[] = [];
  const cameras: FakeCamera[] = [];
  const deps: EyeDeps = {
    openCamera: async () => {
      const camera = new FakeCamera();
      cameras.push(camera);
      return camera;
    },
    connect: async (url, token) => {
      log.push(`connect ${url} ${token}`);
      const room = new FakeRoom();
      rooms.push(room);
      return room;
    },
    rejoin: async () => {
      log.push("rejoin");
      return { url: "wss://eye", token: `t${log.length}` };
    },
    holdWakeLock: async () => void log.push("wake"),
    releaseWakeLock: async () => void log.push("sleep"),
    wait: async () => undefined,
    ...overrides,
  };
  const states: EyeState[] = [];
  const session = new EyeSession(deps, first, (s) => states.push(s));
  return { session, deps, log, rooms, cameras, states };
}

describe("EyeSession", () => {
  it("opens the camera, joins, publishes and keeps the screen on", async () => {
    const { session, log, rooms, states } = harness();
    await session.start();
    expect(log).toEqual(["connect wss://eye t0", "wake"]);
    expect(rooms[0]?.published).not.toBeNull();
    expect(states.at(-1)).toBe("live");
  });

  it("unpublishes as soon as the page is hidden (a lock), and resumes when visible", async () => {
    const { session, rooms, cameras, states, log } = harness();
    await session.start();
    await session.hidden();
    expect(rooms[0]?.published).toBeNull();
    expect(cameras[0]?.stopped).toBe(true);
    expect(states.at(-1)).toBe("paused");
    expect(log.at(-1)).toBe("sleep");
    await session.visible();
    expect(rooms[0]?.published).not.toBeNull();
    expect(cameras).toHaveLength(2);
    expect(states.at(-1)).toBe("live");
  });

  it("rejoins with a fresh token when the room dropped while hidden", async () => {
    const { session, rooms, log, states } = harness();
    await session.start();
    await session.hidden();
    rooms[0]?.drop();
    await session.visible();
    expect(log).toContain("rejoin");
    expect(rooms).toHaveLength(2);
    expect(rooms[1]?.published).not.toBeNull();
    expect(states.at(-1)).toBe("live");
  });

  it("reconnects by itself after a drop, backing off between attempts", async () => {
    const waits: number[] = [];
    let failures = 2;
    const { session, rooms, states } = harness({
      wait: async (ms) => void waits.push(ms),
      rejoin: async () => {
        if (failures-- > 0) throw new Error("offline");
        return { url: "wss://eye", token: "fresh" };
      },
    });
    await session.start();
    rooms[0]?.drop();
    await session.settled();
    expect(states).toContain("reconnecting");
    expect(states.at(-1)).toBe("live");
    expect(waits).toEqual([1_000, 2_000, 4_000]);
    expect(rooms).toHaveLength(2);
  });

  it("stops for good when the pairing was revoked", async () => {
    const { session, rooms, states } = harness({
      rejoin: async () => {
        throw new PairingError("pairing-revoked", "This pairing was cancelled.", true);
      },
    });
    await session.start();
    rooms[0]?.drop();
    await session.settled();
    expect(states.at(-1)).toBe("ended");
  });

  it("says the interview is over, not that the code was cancelled", async () => {
    const { session, rooms, states, log } = harness({
      rejoin: async () => {
        throw new PairingError("interview-over", "The interview is over.", true);
      },
    });
    await session.start();
    rooms[0]?.drop();
    await session.settled();
    expect(states.at(-1)).toBe("over");
    expect(log.at(-1)).toBe("sleep"); // the phone may turn its screen off again
  });

  it("reports a camera that trying again can't fix", async () => {
    const missing = cameraError("NotFoundError");
    const { session, states } = harness({
      openCamera: async () => {
        throw missing;
      },
    });
    await expect(session.start()).rejects.toBe(missing);
    expect(states.at(-1)).toBe("failed");
  });

  it("waits for the person when the camera was refused, then carries on", async () => {
    let refused = true;
    const base = harness();
    const { session, states, rooms } = harness({
      openCamera: async () => {
        if (refused) throw cameraError("NotAllowedError");
        return base.deps.openCamera();
      },
    });
    await session.start();
    expect(states.at(-1)).toBe("blocked");
    session.online(); // the network coming back asks nobody for the camera
    await settle();
    expect(states.at(-1)).toBe("blocked");
    await session.retry(); // still refused
    expect(states.at(-1)).toBe("blocked");
    refused = false;
    await session.retry();
    expect(states.at(-1)).toBe("live");
    expect(rooms.at(-1)?.published).not.toBeNull();
  });

  it("tries again when the person comes back from the settings", async () => {
    let refused = true;
    const base = harness();
    const { session, states } = harness({
      openCamera: async () => {
        if (refused) throw cameraError("NotAllowedError");
        return base.deps.openCamera();
      },
    });
    await session.start();
    await session.hidden();
    refused = false;
    await session.visible();
    expect(states.at(-1)).toBe("live");
  });

  it("keeps trying when the first connection fails, instead of giving up", async () => {
    let failures = 3;
    const base = harness();
    const { session, states } = harness({
      connect: async (url, token) => {
        if (failures-- > 0) throw new Error("offline");
        return base.deps.connect(url, token);
      },
    });
    await session.start();
    await session.settled();
    expect(states).toEqual(["starting", "reconnecting", "live"]);
  });

  it("asks for a fresh token when the first one ran out while placing the phone", async () => {
    const { session, log, states } = harness({}, null);
    await session.start();
    expect(log.slice(0, 2)).toEqual(["rejoin", "connect wss://eye t1"]);
    expect(states.at(-1)).toBe("live");
  });

  it("tells the server at once when a call takes the camera, and takes it back after", async () => {
    let busy = 2;
    const waits: number[] = [];
    const base = harness();
    let opened = 0;
    const { session, rooms, states } = harness({
      wait: async (ms) => void waits.push(ms),
      openCamera: async () => {
        opened += 1;
        if (opened > 1 && busy-- > 0) throw cameraError("NotReadableError");
        return base.deps.openCamera();
      },
    });
    await session.start();
    base.cameras[0]?.take();
    expect(states.at(-1)).toBe("interrupted");
    await settle();
    expect(rooms[0]?.unpublished).toBeGreaterThan(0);
    expect(base.cameras[0]?.stopped).toBe(true);
    await session.settled();
    expect(waits).toEqual([1_000, 2_000, 4_000]);
    expect(states.at(-1)).toBe("live");
    expect(rooms).toHaveLength(1); // the same room: only the camera was away
    expect(rooms[0]?.published).not.toBeNull();
  });

  it("follows LiveKit mending the connection itself, without joining twice", async () => {
    const { session, rooms, states } = harness();
    await session.start();
    rooms[0]?.link(false);
    expect(states.at(-1)).toBe("reconnecting");
    rooms[0]?.link(true);
    expect(states.at(-1)).toBe("live");
    expect(rooms).toHaveLength(1);
  });

  it("asks for the camera again when it was lost while the connection was down", async () => {
    const { session, rooms, cameras, states } = harness();
    await session.start();
    rooms[0]?.link(false);
    cameras[0]?.take();
    rooms[0]?.link(true);
    await session.settled();
    expect(states.at(-1)).toBe("live");
    expect(cameras).toHaveLength(2);
    expect(cameras[1]?.stopped).toBe(false);
  });

  it("says goodbye late when the phone locked while the connection was down", async () => {
    const { session, rooms, states } = harness();
    await session.start();
    rooms[0]?.link(false);
    await session.hidden();
    expect(rooms[0]?.unpublished).toBe(0); // nobody would have heard it
    rooms[0]?.link(true);
    expect(rooms[0]?.unpublished).toBe(1);
    expect(states.at(-1)).toBe("paused");
  });

  it("leaves the old room before joining again, so it can't throw the new one out", async () => {
    const { session, rooms } = harness();
    await session.start();
    rooms[0]?.link(false);
    await session.hidden();
    await session.visible();
    expect(rooms).toHaveLength(2);
    expect(rooms[0]?.connected).toBe(false);
    expect(rooms[1]?.published).not.toBeNull();
  });

  it("goes on trying for as long as the network is away, at most 15 s apart", async () => {
    const waits: number[] = [];
    let failures = 60;
    const { session, rooms, states } = harness({
      wait: async (ms) => void waits.push(ms),
      rejoin: async () => {
        if (failures-- > 0) throw new PairingError("network", "unreachable", false);
        return { url: "wss://eye", token: "fresh" };
      },
    });
    await session.start();
    rooms[0]?.drop();
    await session.settled();
    expect(states.at(-1)).toBe("live");
    expect(waits).toHaveLength(61);
    expect(Math.max(...waits)).toBe(15_000);
  });

  it("tries at once when the network comes back", async () => {
    const { session, rooms, states } = harness({ wait: () => new Promise(() => undefined) });
    await session.start();
    rooms[0]?.drop();
    await settle();
    expect(states.at(-1)).toBe("reconnecting");
    session.online();
    await session.settled();
    expect(states.at(-1)).toBe("live");
  });

  it("lets the camera go when joining fails, so retries don't pile up open cameras", async () => {
    let connects = 0;
    const base = harness();
    const { session, cameras } = harness({
      connect: async (url, token) => {
        connects += 1;
        if (connects === 2 || connects === 3) throw new Error("offline");
        return base.deps.connect(url, token);
      },
    });
    await session.start();
    base.rooms.at(-1)?.drop();
    await session.settled();
    expect(cameras).toHaveLength(4);
    expect(cameras.slice(0, -1).every((c) => c.stopped)).toBe(true);
    expect(cameras.at(-1)?.stopped).toBe(false);
  });

  it("stays paused when the phone locks while a reconnection is under way", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    let first = true;
    const { session, rooms, states } = harness({
      rejoin: async () => {
        if (first) {
          first = false;
          await gate;
        }
        return { url: "wss://eye", token: "fresh" };
      },
    });
    await session.start();
    rooms[0]?.drop();
    await settle(); // as far as asking for a token
    await session.hidden();
    release();
    await session.settled();
    expect(states.at(-1)).toBe("paused");
    expect(rooms.at(-1)?.published).toBeNull();
    await session.visible();
    expect(states.at(-1)).toBe("live");
    expect(rooms.at(-1)?.published).not.toBeNull();
  });

  it("never joins twice at once when the phone is locked and unlocked quickly", async () => {
    let joining = 0;
    let most = 0;
    const base = harness();
    const { session, states } = harness({
      connect: async (url, token) => {
        joining += 1;
        most = Math.max(most, joining);
        await settle();
        joining -= 1;
        return base.deps.connect(url, token);
      },
    });
    await session.start();
    base.rooms[0]?.drop();
    await settle();
    await session.hidden();
    const back = session.visible();
    await session.hidden();
    await Promise.all([back, session.visible()]);
    expect(most).toBe(1);
    expect(states.at(-1)).toBe("live");
  });
});
