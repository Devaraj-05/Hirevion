import { describe, expect, it } from "vitest";
import { measure, type Screen } from "./gaze-eval";
import { people } from "./gaze-people";
import { parseGazeRecordings } from "./gaze-recordings";
import {
  AWAY_MS,
  asRecorded,
  LOOK_MS,
  recordedFrame,
  recordingFile,
  SETTLE_MS,
  targets,
  trueLook,
} from "./recording-plan";
import { mulberry32 } from "./synthetic";

const screen: Screen = { widthCm: 34.5, heightCm: 19.4, distanceCm: 55, cameraAboveCm: 1 };
const about = {
  id: "volunteer-1",
  tags: ["glasses"],
  consent: "Agreed on paper, 2026-12-22",
  source: "Recorded for this test",
  screen,
};

describe("recording a volunteer's eye movement (C9)", () => {
  it("asks for looks all over the screen and a long one at each paper mark", () => {
    const plan = targets(screen, mulberry32(1));
    const onScreen = plan.filter((target) => target.mark === null);
    expect(onScreen).toHaveLength(24);
    expect(onScreen.every(({ at }) => at.x > 0 && at.x < 1 && at.y > 0 && at.y < 1)).toBe(true);
    expect(onScreen.every((target) => target.forMs === LOOK_MS)).toBe(true);
    const away = plan.filter((target) => target.mark !== null);
    expect(away.map((target) => target.mark)).toEqual(["left", "below", "right"]);
    expect(away.every((target) => target.forMs === AWAY_MS)).toBe(true);
    expect(away[0]?.at.x).toBeCloseTo(-20 / 34.5);
    expect(away[1]?.at.y).toBeCloseTo(1 + 20 / 19.4);
  });

  it("counts a look only once the eyes had time to get there", () => {
    const at = { x: 0.2, y: 0.8 };
    const look = trueLook({ at, forMs: LOOK_MS, mark: null }, 1_000);
    expect(look).toEqual({ start: 1_000 + SETTLE_MS, end: 1_000 + LOOK_MS, at });
  });

  it("keeps six face points and the eyes, and nothing that shows who it is", () => {
    const mesh = Array.from({ length: 478 }, (_, index) => ({ x: index / 478, y: 0.5 }));
    const shapes = [
      { categoryName: "eyeLookDownLeft", score: 0.123456789 },
      { categoryName: "eyeBlinkRight", score: 0.1 },
      { categoryName: "mouthSmileLeft", score: 0.9 },
    ];
    const kept = recordedFrame(12.6, mesh, shapes, 0.5);
    expect(Object.keys(kept.points)).toEqual(["1", "33", "152", "234", "263", "454"]);
    expect(kept.shapes).toEqual({ eyeLookDownLeft: 0.12346, eyeBlinkRight: 0.1 });
    expect(kept.t).toBe(13);
  });

  it("saves a file the measurement reads, with the same answer", () => {
    const [person] = people({ each: 1, minutes: 2 });
    if (!person?.check) throw new Error("no generated person");
    const check = [...person.check.frames];
    const frames = [...person.frames];
    const file = recordingFile(
      { ...about, screen: person.screen },
      { clicks: person.check.clicks, frames: check.map(asRecorded) },
      frames.map(asRecorded),
      person.looks,
    );
    const [read] = parseGazeRecordings(JSON.parse(JSON.stringify(file)));
    if (!read) throw new Error("nothing was read");
    expect(read.profile).toBe("glasses");
    const direct = measure({ ...person, check: { ...person.check, frames: check }, frames });
    const saved = measure(read);
    expect(saved.passed).toBe(direct.passed);
    expect(saved.quality).toBeCloseTo(direct.quality ?? 0, 2);
    expect(saved.errorDegrees?.median).toBeCloseTo(direct.errorDegrees?.median ?? 0, 1);
  });
});
