import { describe, expect, it, vi } from "vitest";
import type { ServicesStarted } from "../native/commands";
import type { MediaRecording } from "../recording/recorder";
import { DEFAULT_VISION_CONFIG } from "../vision/config";
import type { CameraEvent } from "../vision/types";
import type { StoredEyeCheck } from "./eye-check-store";
import {
  type FaceStartOptions,
  InterviewServices,
  type LocalTracks,
  liveLabel,
  type ServicesDeps,
  type ServicesOptions,
  serverIso,
} from "./services";

// The tests run in Node, which has no MediaStream.
vi.stubGlobal(
  "MediaStream",
  class {
    constructor(readonly tracks: MediaStreamTrack[] = []) {}
    getTracks() {
      return this.tracks;
    }
  },
);

const EVENTS = {
  trackRefused: "hv:track-refused",
  stopMedia: "hv:stop-media",
  snapshotRequest: "hv:snapshot-request",
};
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0]);

function track(kind: "camera" | "mic", state: "live" | "ended" = "live") {
  return {
    kind,
    label: kind === "camera" ? "Integrated Camera" : "Array Microphone",
    readyState: state,
    addEventListener: vi.fn(),
    stop: vi.fn(),
  } as unknown as MediaStreamTrack & { stop: ReturnType<typeof vi.fn> };
}

function tracks(overrides: Partial<LocalTracks> = {}): LocalTracks {
  return { camera: track("camera"), mic: track("mic"), owned: false, ...overrides };
}

const ALL_UP: ServicesStarted = {
  proctoring: true,
  monitoring: true,
  recording: true,
  screen: true,
  policy: { thresholds: { FACE_ABSENT: { warn_after_ms: 1000 } }, accommodations: [] },
  problems: [],
};

function event(): CameraEvent {
  return {
    event: "FACE_ABSENT",
    source: "camera",
    started_at: "2026-10-12T05:01:02.120Z",
    duration_ms: 5000,
    confidence: 1,
    evidence: [],
    details: { phase: "ended", level: "warning", frames: 10 },
  };
}

function harness(
  started: ServicesStarted | ServicesStarted[] = ALL_UP,
  extra: Partial<ServicesOptions> = {},
) {
  const log: string[] = [];
  const answers = Array.isArray(started) ? [...started] : [started];
  const recording = {
    mode: "media-recorder",
    tracks: ["camera", "mic"],
    setServerOffset: vi.fn(),
    stopTrack: vi.fn(async () => null),
    stop: vi.fn(async () => {
      log.push("recording.stop");
      return [];
    }),
  } as unknown as MediaRecording;
  let faceOptions: FaceStartOptions | null = null;
  const handlers = new Map<string, (payload: unknown) => void>();
  const scheduled: (() => void)[] = [];
  const enqueue = vi.fn(async () => {
    log.push("enqueue");
  });
  const deps: ServicesDeps = {
    servicesStart: vi.fn(async () => {
      log.push("services.start");
      return answers.length > 1
        ? (answers.shift() as ServicesStarted)
        : (answers[0] as ServicesStarted);
    }),
    servicesStop: vi.fn(async () => {
      log.push("services.stop");
    }),
    setDevices: vi.fn(async () => undefined),
    enqueue,
    clockOffsetMs: vi.fn(async () => 1500),
    startRecording: vi.fn(async () => recording),
    startFace: vi.fn(async (_camera, options) => {
      faceOptions = options;
      return {
        stop: () => {
          log.push("face.stop");
          // Stopping ends the open episodes: one last event.
          options.onEvent(event());
        },
      };
    }),
    visionConfig: vi.fn(() => DEFAULT_VISION_CONFIG),
    listen: vi.fn(async (name, handler) => {
      handlers.set(name, handler);
      return () => handlers.delete(name);
    }),
    schedule: vi.fn((run) => {
      scheduled.push(run);
      return () => {
        const at = scheduled.indexOf(run);
        if (at >= 0) scheduled.splice(at, 1);
      };
    }),
    cameraFrame: vi.fn(async () => JPEG),
    sendSnapshot: vi.fn(async () => null),
    logProblem: vi.fn(async () => null),
  };
  const problems: string[] = [];
  const recovered: string[] = [];
  const ready = vi.fn();
  const services = new InterviewServices("iv-1", deps, {
    events: EVENTS,
    onProblem: (part) => problems.push(part),
    onRecovered: (part) => recovered.push(part),
    onReady: ready,
    ...extra,
  });
  return {
    services,
    deps,
    recording,
    log,
    handlers,
    scheduled,
    problems,
    recovered,
    ready,
    enqueue,
    faceOptions: () => faceOptions,
  };
}

describe("the webview's part of the interview services", () => {
  it("never starts a recorder for what the candidate refused", async () => {
    const h = harness([ALL_UP], { records: () => ["screen", "camera"] });
    const local = tracks();
    await h.services.start(async () => local);
    expect(h.deps.servicesStart).toHaveBeenCalledWith("iv-1", ["screen", "camera"]);
    const [stream] = vi.mocked(h.deps.startRecording).mock.calls[0] ?? [];
    expect(stream?.getTracks()).toEqual([local.camera]);
    // The camera is still watched, and the microphone still used to speak.
    expect(h.deps.startFace).toHaveBeenCalledOnce();
    expect(h.deps.setDevices).toHaveBeenCalledWith("Integrated Camera", "Array Microphone");
  });

  it("records nothing from the webview when neither is agreed to", async () => {
    const h = harness([ALL_UP], { records: () => ["screen"] });
    await h.services.start(async () => tracks());
    expect(h.deps.startRecording).not.toHaveBeenCalled();
    expect(h.problems).toEqual([]);
    expect(h.ready).toHaveBeenCalledOnce();
  });

  it("starts recording and the face module once Rust says they can", async () => {
    const h = harness();
    const local = tracks();

    await h.services.start(async () => local);

    expect(h.deps.servicesStart).toHaveBeenCalledWith("iv-1", null);
    const [stream] = vi.mocked(h.deps.startRecording).mock.calls[0] ?? [];
    expect(stream?.getTracks()).toEqual([local.camera, local.mic]);
    expect(h.deps.startFace).toHaveBeenCalledOnce();
    expect(h.deps.visionConfig).toHaveBeenCalledWith(ALL_UP.policy);
    expect(h.deps.setDevices).toHaveBeenCalledWith("Integrated Camera", "Array Microphone");
    expect(h.ready).toHaveBeenCalledOnce();
    expect(h.problems).toEqual([]);
  });

  it("answers Rust's snapshot request with one frame of the interview's camera", async () => {
    const h = harness();
    const local = tracks();
    await h.services.start(async () => local);
    const ask = h.handlers.get(EVENTS.snapshotRequest);
    if (!ask) throw new Error("no snapshot listener");

    ask({ request_id: "0190f1a2-0000-7000-8000-000000000001" });
    await vi.waitFor(() => expect(h.deps.sendSnapshot).toHaveBeenCalledOnce());

    expect(h.deps.cameraFrame).toHaveBeenCalledWith(local.camera);
    expect(h.deps.sendSnapshot).toHaveBeenCalledWith("0190f1a2-0000-7000-8000-000000000001", JPEG);
  });

  it("sends nothing for a malformed request or a camera that isn't live", async () => {
    const h = harness();
    await h.services.start(async () => tracks({ camera: track("camera", "ended") }));
    const ask = h.handlers.get(EVENTS.snapshotRequest);
    if (!ask) throw new Error("no snapshot listener");

    ask({});
    ask("r1");
    ask({ request_id: "0190f1a2-0000-7000-8000-000000000001" });
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(h.deps.cameraFrame).not.toHaveBeenCalled();
    expect(h.deps.sendSnapshot).not.toHaveBeenCalled();
  });

  it("stamps face events in server time and sends them to Rust", async () => {
    const h = harness();
    await h.services.start(async () => tracks());
    const options = h.faceOptions();
    if (!options) throw new Error("the face module wasn't started");

    options.onEvent(event());

    expect(h.enqueue).toHaveBeenCalledWith(event());
    const iso = options.toServerIso(1000);
    expect(iso).toBe(new Date(performance.timeOrigin + 1000 + 1500).toISOString());
  });

  it("starts nothing in the webview when Rust started nothing (the stub)", async () => {
    const h = harness({ ...ALL_UP, proctoring: false, recording: false, monitoring: false });
    const getTracks = vi.fn(async () => tracks());

    await h.services.start(getTracks);

    expect(getTracks).not.toHaveBeenCalled();
    expect(h.deps.startRecording).not.toHaveBeenCalled();
    expect(h.deps.startFace).not.toHaveBeenCalled();
  });

  it("asks again for a part that failed, and starts it when it comes up", async () => {
    const h = harness([
      {
        ...ALL_UP,
        proctoring: false,
        monitoring: false,
        policy: null,
        problems: [{ part: "proctoring", code: "network" }],
      },
      ALL_UP,
    ]);

    await h.services.start(async () => tracks());
    expect(h.deps.startFace).not.toHaveBeenCalled();
    expect(h.deps.startRecording).toHaveBeenCalledOnce();
    expect(h.problems).toEqual(["proctoring"]);
    expect(h.scheduled).toHaveLength(1);

    h.scheduled[0]?.();
    await vi.waitFor(() => expect(h.deps.startFace).toHaveBeenCalledOnce());
    // Recording was already running and isn't started twice.
    expect(h.deps.startRecording).toHaveBeenCalledOnce();
    expect(h.ready).toHaveBeenCalledOnce();
  });

  it("keeps retrying for the whole interview: an outage at the start can last minutes", async () => {
    const failing: ServicesStarted = {
      ...ALL_UP,
      proctoring: false,
      recording: false,
      policy: null,
      problems: [{ part: "recording", code: "recording-unavailable" }],
    };
    const h = harness(failing);
    await h.services.start(async () => tracks());
    for (let attempt = 0; attempt < 10; attempt += 1) {
      h.scheduled.shift()?.();
      await vi.waitFor(() => undefined);
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
    expect(vi.mocked(h.deps.servicesStart).mock.calls.length).toBe(11);
  });

  it("stops in order: face, its last events, recording, then Rust", async () => {
    const h = harness();
    await h.services.start(async () => tracks());
    h.log.length = 0;

    await h.services.stop();

    expect(h.log).toEqual(["face.stop", "enqueue", "recording.stop", "services.stop"]);
  });

  it("still stops Rust when the recording or the call to Rust fails", async () => {
    const h = harness();
    await h.services.start(async () => tracks());
    vi.mocked(h.recording.stop).mockRejectedValueOnce(new Error("encoder"));
    vi.mocked(h.deps.servicesStop).mockRejectedValueOnce(new Error("gone"));

    await expect(h.services.stop()).resolves.toBeUndefined();
    expect(h.deps.servicesStop).toHaveBeenCalledOnce();
  });

  it("stops a track the server won't take", async () => {
    const h = harness();
    await h.services.start(async () => tracks());

    h.handlers.get(EVENTS.trackRefused)?.("camera");
    h.handlers.get(EVENTS.trackRefused)?.("screen-1");
    h.handlers.get(EVENTS.trackRefused)?.(42);

    expect(h.recording.stopTrack).toHaveBeenCalledTimes(1);
    expect(h.recording.stopTrack).toHaveBeenCalledWith("camera");
  });

  it("stops the media when Rust says the services are stopping", async () => {
    const h = harness();
    await h.services.start(async () => tracks());
    h.log.length = 0;

    h.handlers.get(EVENTS.stopMedia)?.(null);
    await vi.waitFor(() => expect(h.log).toContain("recording.stop"));
    expect(h.log).toEqual(["face.stop", "enqueue", "recording.stop"]);
  });

  it("lets go of the webview's part without stopping Rust when the screen goes away", async () => {
    const h = harness();
    await h.services.start(async () => tracks());

    h.services.dispose();
    await vi.waitFor(() => expect(h.recording.stop).toHaveBeenCalled());

    expect(h.deps.servicesStop).not.toHaveBeenCalled();
    expect(h.handlers.size).toBe(0);
  });

  it("stops the camera and microphone it opened itself, and only those", async () => {
    const own = harness();
    const ownTracks = tracks({ owned: true });
    await own.services.start(async () => ownTracks);
    await own.services.stop();
    expect(ownTracks.camera?.stop).toHaveBeenCalled();
    expect(ownTracks.mic?.stop).toHaveBeenCalled();

    const shared = harness();
    const sharedTracks = tracks({ owned: false });
    await shared.services.start(async () => sharedTracks);
    await shared.services.stop();
    expect(sharedTracks.camera?.stop).not.toHaveBeenCalled();
  });

  it("keeps going when Rust can't be reached at first", async () => {
    const h = harness();
    vi.mocked(h.deps.servicesStart).mockRejectedValueOnce({ code: "network" });

    await h.services.start(async () => tracks());

    expect(h.problems).toEqual(["proctoring"]);
    expect(h.scheduled).toHaveLength(1);
  });
});

describe("honest checks (C8-15, the owner's run of 2026-12-02)", () => {
  it("logs why each part failed, Rust's parts with their code", async () => {
    const h = harness({
      ...ALL_UP,
      proctoring: false,
      monitoring: false,
      policy: null,
      problems: [{ part: "proctoring", code: "network" }],
    });
    await h.services.start(async () => tracks());
    expect(h.deps.logProblem).toHaveBeenCalledWith("proctoring", "network");
  });

  it("restarts only the face module when it fails mid-interview, and says when it's back", async () => {
    const h = harness();
    await h.services.start(async () => tracks());
    h.log.length = 0;

    h.faceOptions()?.onError("the face worker didn't answer within 2000 ms");
    expect(h.problems).toEqual(["vision"]);
    expect(h.deps.logProblem).toHaveBeenCalledWith(
      "vision",
      "the face worker didn't answer within 2000 ms",
    );
    expect(h.scheduled).toHaveLength(1);

    h.scheduled[0]?.();
    await vi.waitFor(() => expect(h.recovered).toEqual(["vision"]));
    expect(h.deps.startFace).toHaveBeenCalledTimes(2);
    expect(h.log).toContain("face.stop");
    expect(h.deps.servicesStart).toHaveBeenCalledOnce();
  });

  it("cancels the restart when the face module comes back by itself", async () => {
    const h = harness();
    await h.services.start(async () => tracks());
    const options = h.faceOptions();
    options?.onError("no frame was analysed for 15 s");
    expect(h.scheduled).toHaveLength(1);

    options?.onRecovered();
    expect(h.recovered).toEqual(["vision"]);
    expect(h.scheduled).toHaveLength(0);
    expect(h.deps.startFace).toHaveBeenCalledOnce();
  });

  it("gives up restarting the face module after a few attempts", async () => {
    const h = harness();
    await h.services.start(async () => tracks());
    vi.mocked(h.deps.startFace).mockRejectedValue(new Error("MediaPipe didn't load"));
    h.faceOptions()?.onError("the face worker crashed");
    for (let attempt = 0; attempt < 10; attempt += 1) {
      h.scheduled.shift()?.();
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
    // The first start, then five restarts.
    expect(h.deps.startFace).toHaveBeenCalledTimes(6);
    expect(h.recovered).toEqual([]);
  });
});

describe("the eye check in the interview (C8-16)", () => {
  const at = (yaw: number, pitch: number) => ({ yaw, pitch, eyeX: 0, eyeY: 0 });
  const CHECK: StoredEyeCheck = {
    verdict: "passed",
    corners: {
      topLeft: at(0.1, 0.3),
      topRight: at(-0.1, 0.3),
      bottomRight: at(-0.1, 0.5),
      bottomLeft: at(0.1, 0.5),
    },
    centre: at(0, 0.4),
    at: "2026-12-02T16:00:00.000Z",
    sent: false,
  };

  it("sends it once with the face module, which judges gaze against it", async () => {
    const sent = vi.fn();
    const h = harness(ALL_UP, { eyeCheck: CHECK, onEyeCheckSent: sent });
    await h.services.start(async () => tracks());
    const options = h.faceOptions();
    expect(options?.calibration).toEqual({ corners: CHECK.corners, centre: CHECK.centre });
    expect(options?.trackGaze).toBe(true);
    const events = vi.mocked(h.deps.enqueue).mock.calls.map(([event]) => event.event);
    expect(events).toEqual(["GAZE_CALIBRATED"]);
    expect(sent).toHaveBeenCalledOnce();

    // A face restart doesn't send it again.
    options?.onError("the face worker crashed");
    h.scheduled[0]?.();
    await vi.waitFor(() => expect(h.recovered).toEqual(["vision"]));
    const again = vi
      .mocked(h.deps.enqueue)
      .mock.calls.filter(([e]) => e.event === "GAZE_CALIBRATED");
    expect(again).toHaveLength(1);
  });

  it("doesn't send one already sent (a reconnect), and judges gaze without a failed one", async () => {
    const h = harness(ALL_UP, {
      eyeCheck: { ...CHECK, verdict: "failed", reason: "not_centred", sent: true },
    });
    await h.services.start(async () => tracks());
    expect(h.enqueue).not.toHaveBeenCalled();
    expect(h.faceOptions()?.calibration).toBeNull();
  });
});

describe("time and device helpers", () => {
  it("shifts the browser clock to the server's", () => {
    const iso = serverIso(-250)(0);
    expect(iso).toBe(new Date(performance.timeOrigin - 250).toISOString());
  });

  it("names only a live device", () => {
    expect(liveLabel(track("camera"))).toBe("Integrated Camera");
    expect(liveLabel(track("camera", "ended"))).toBeNull();
    expect(liveLabel(null)).toBeNull();
  });
});
