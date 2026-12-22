import { beforeEach, describe, expect, it } from "vitest";
import { COME_BACK_MS, LookAwayCheck } from "./look-aways";
import type { CameraEvent, Phase } from "./types";

const lookAway = (startedAt: string, phase: Phase): CameraEvent => ({
  event: "GAZE_DEVIATION",
  source: "camera",
  started_at: startedAt,
  duration_ms: 12_000,
  confidence: 0.8,
  evidence: [],
  details: { phase, level: "warning", frames: 90, direction: "left" },
});

describe("a look away from a screen that isn't where the eye check says", () => {
  let sent: CameraEvent[];
  let check: LookAwayCheck;

  beforeEach(() => {
    sent = [];
    check = new LookAwayCheck((event) => sent.push(event));
    check.look(0, true);
    check.reported(lookAway("a", "started"), 10_000);
  });

  it("counts when the candidate comes back to the screen", () => {
    check.look(30_000, false);
    check.reported(lookAway("a", "ended"), 31_000);
    check.look(30_000 + COME_BACK_MS - 1, true);
    check.look(30_000 + 3 * COME_BACK_MS, true);
    check.stop();
    expect(sent).toEqual([]);
  });

  it("is taken back, once and as the same episode, when they never do", () => {
    check.look(30_000, false);
    check.reported(lookAway("a", "ended"), 31_000);
    check.look(30_000 + COME_BACK_MS - 1, false);
    expect(sent).toEqual([]);
    check.look(30_000 + COME_BACK_MS, false);
    check.look(30_000 + COME_BACK_MS + 100, false);
    check.stop();
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({
      event: "GAZE_DEVIATION",
      started_at: "a",
      duration_ms: 12_000,
      details: { phase: "ended", unmeasured: true, direction: "left" },
    });
  });

  it("is taken back when the interview ends before they came back", () => {
    check.look(30_000, false);
    check.stop();
    expect(sent.map((event) => event.started_at)).toEqual(["a"]);
  });

  it("leaves an older one alone: they looked at the screen after it", () => {
    check.reported(lookAway("a", "ended"), 20_000);
    check.look(90_000, true);
    check.reported(lookAway("b", "started"), 100_000);
    check.look(120_000, false);
    check.stop();
    expect(sent.map((event) => event.started_at)).toEqual(["b"]);
  });
});
