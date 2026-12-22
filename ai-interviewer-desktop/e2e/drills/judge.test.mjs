// What makes a chaos drill pass (B5, ADR-0106): the interview ended, an answer came after the
// fault, every track is complete, the fault's events are there and no event came twice.
import { describe, expect, it } from "vitest";
import { coverage, judge, recordingsComplete } from "./judge.mjs";

const complete = {
  camera: { segments: 9, acknowledged: 9, missing: [] },
  mic: { segments: 9, acknowledged: 9, missing: [] },
  "screen-1": { segments: 9, acknowledged: 9, missing: [] },
};

function verified(overrides = {}) {
  return {
    status: "completed",
    completed: true,
    questions: [
      { position: 1, answers: 1, answered_at: "2026-12-22T10:00:10.123456+00:00" },
      { position: 2, answers: 1, answered_at: "2026-12-22T10:05:10.5+00:00" },
      { position: 3, answers: 0, answered_at: null },
    ],
    recordings: complete,
    events: { TELEMETRY_GAP: 1, FACE_NOT_VISIBLE: 3 },
    duplicate_client_seqs: [],
    ...overrides,
  };
}

const fault = { from: "2026-12-22T10:01:00Z", to: "2026-12-22T10:04:00Z" };
const failed = (checks) => checks.filter((check) => !check.ok).map((check) => check.check);

describe("recordingsComplete", () => {
  it("wants the camera, the microphone and a screen, each fully acknowledged", () => {
    expect(recordingsComplete(complete)).toEqual({ ok: true, problems: [] });
    const { mic: _, ...noMic } = complete;
    expect(recordingsComplete(noMic).problems).toEqual(["mic: no segments"]);
    expect(
      recordingsComplete({ ...complete, camera: { segments: 9, acknowledged: 7, missing: [3] } })
        .problems,
    ).toEqual(["camera: 7 of 9 acknowledged, missing 3"]);
  });

  it("lets a restarted recording skip as many numbers as the time it stood still", () => {
    const jump = (numbers, seconds) => ({
      ...complete,
      camera: { ...complete.camera, skipped: [{ after: 4, numbers, seconds }] },
    });
    expect(recordingsComplete(jump(18, 178)).ok).toBe(true);
    expect(recordingsComplete(jump(1, 0.4)).ok).toBe(true); // the window it stopped in
    expect(recordingsComplete(jump(3, 0.4)).problems).toEqual([
      "camera: 3 numbers after 4 for 0 s",
    ]);
  });
});

describe("coverage", () => {
  const interview = { started_at: "2026-12-22T10:00:00Z", completed_at: "2026-12-22T10:06:00Z" };
  const track = (...spans) => ({
    ...complete.camera,
    spans: spans.map((span) => span.map((time) => `2026-12-22T10:${time}Z`)),
  });
  const all = (one) => ({ camera: one, mic: one, "screen-1": one });

  it("accepts one that runs from start to end, but for a hole at the fault", () => {
    const whole = track(["00:05", "01:02"], ["04:06", "05:58"]);
    expect(coverage(all(whole), interview, fault)).toEqual([]);
  });

  it("finds one that stops early, starts late or has another hole", () => {
    expect(coverage(all(track(["00:05", "03:00"])), interview, fault)[0]).toBe(
      "camera: stops 180 s before the end",
    );
    expect(coverage(all(track(["02:00", "05:58"])), interview, fault)[0]).toBe(
      "camera: starts 120 s late",
    );
    expect(coverage(all(track(["00:05", "04:30"], ["05:30", "05:58"])), interview, fault)[0]).toBe(
      "camera: 60 s missing at 10:04:30",
    );
  });
});

describe("judge", () => {
  it("passes a drill that ended, resumed, recorded everything and raised its events", () => {
    expect(failed(judge(verified(), { events: ["TELEMETRY_GAP"] }, fault))).toEqual([]);
  });

  it("fails each part on its own", () => {
    const checks = judge(
      verified({
        status: "in_progress",
        completed: false,
        questions: [{ position: 1, answers: 1, answered_at: "2026-12-22T10:00:10+00:00" }],
        recordings: { ...complete, mic: { segments: 9, acknowledged: 8, missing: [] } },
        events: {},
        duplicate_client_seqs: [4],
      }),
      { events: ["SESSION_INTERRUPTED", "SESSION_RESUMED"] },
      fault,
    );
    expect(failed(checks)).toEqual([
      "interview ended",
      "answered after the fault",
      "recordings complete",
      "events",
      "no duplicate events",
    ]);
    expect(checks.find((check) => check.check === "events").detail).toBe(
      "missing SESSION_INTERRUPTED, SESSION_RESUMED",
    );
  });

  it("fails on a repeated event and on a fault that never happened", () => {
    const checks = judge(
      verified({ events: { CAMERA_DISCONNECTED: 2, CAMERA_RECONNECTED: 1, MIC_DISCONNECTED: 1 } }),
      { events: ["CAMERA_DISCONNECTED", "CAMERA_RECONNECTED"] },
      fault,
    );
    expect(checks.find((check) => check.check === "events").detail).toBe(
      "CAMERA_DISCONNECTED came 2 times; unexpected MIC_DISCONNECTED",
    );
    const allowed = { events: ["TELEMETRY_GAP"], allowed: ["SCREEN_CAPTURE_STOPPED"] };
    const both = verified({ events: { TELEMETRY_GAP: 1, SCREEN_CAPTURE_STOPPED: 1 } });
    expect(failed(judge(both, allowed, fault))).toEqual([]);
  });

  it("counts an evaluated interview as ended", () => {
    expect(
      failed(judge(verified({ status: "evaluated", events: {} }), { events: [] }, fault)),
    ).toEqual([]);
  });
});
