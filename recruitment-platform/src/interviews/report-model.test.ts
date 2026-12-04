import { describe, expect, it } from "vitest";
import {
  criteriaAverages,
  integrityLevel,
  pictureMatches,
  scoreBand,
  topEvents,
} from "./report-model";

describe("the AI score band (C8-19)", () => {
  it("words the overall score, never as a hiring decision", () => {
    expect(scoreBand(8.4)).toBe("strong");
    expect(scoreBand(8)).toBe("strong");
    expect(scoreBand(6.5)).toBe("good");
    expect(scoreBand(4)).toBe("mixed");
    expect(scoreBand(2.23)).toBe("weak");
    expect(scoreBand(null)).toBeNull();
  });
});

describe("the integrity level", () => {
  it("is serious with a critical event, concerns with warnings only, else clean", () => {
    expect(integrityLevel({ CRITICAL: 12, WARNING: 8, INFO: 1 })).toBe("serious");
    expect(integrityLevel({ CRITICAL: 0, WARNING: 2, INFO: 4 })).toBe("concerns");
    expect(integrityLevel({ INFO: 3 })).toBe("clean");
    expect(integrityLevel(null)).toBeNull();
  });
});

describe("the score per criterion", () => {
  it("averages each criterion over the questions that have it, in the rubric's order", () => {
    const averages = criteriaAverages([
      { scores: { relevance: 8, clarity: 4, correctness: 6 } },
      { scores: { relevance: 6, clarity: 6 } },
      { scores: {} },
    ]);
    expect(averages).toEqual([
      { criterion: "relevance", average: 7, count: 2 },
      { criterion: "correctness", average: 6, count: 1 },
      { criterion: "clarity", average: 5, count: 2 },
    ]);
  });
});

describe("the most serious events", () => {
  const event = (id: string, name: string, severity: string, offset: number | null) => ({
    id,
    event: name,
    severity,
    offset_ms: offset,
  });

  it("puts critical first, then the earliest, without information or the app list", () => {
    const top = topEvents(
      [
        event("a", "GAZE_DEVIATION", "WARNING", 1_000),
        event("b", "BLOCKED_PROCESS_DETECTED", "CRITICAL", 9_000),
        event("c", "VM_DETECTED", "INFO", 0),
        event("d", "PROCESS_INVENTORY", "CRITICAL", 0),
        event("e", "PHONE_DETECTED", "CRITICAL", 5_000),
        event("f", "FACE_ABSENT", "WARNING", 500),
      ],
      3,
    );
    expect(top.map((item) => item.event.id)).toEqual(["e", "b", "f"]);
  });

  it("names each kind of event once, with how many times it happened", () => {
    const top = topEvents(
      [
        event("a", "BLOCKED_PROCESS_DETECTED", "CRITICAL", 5_000),
        event("b", "BLOCKED_PROCESS_DETECTED", "CRITICAL", 5_000),
        event("c", "BLOCKED_PROCESS_DETECTED", "CRITICAL", 9_000),
        event("d", "GAZE_DEVIATION", "WARNING", 60_000),
      ],
      3,
    );
    expect(top.map((item) => [item.event.event, item.count])).toEqual([
      ["BLOCKED_PROCESS_DETECTED", 3],
      ["GAZE_DEVIATION", 1],
    ]);
  });
});

describe("the picture filter", () => {
  const looking = { event: "GAZE_DEVIATION", severity: "WARNING" };
  it("keeps a picture whose event matches the kind and the severity", () => {
    expect(pictureMatches(looking, { kind: "all", severity: "all" })).toBe(true);
    expect(pictureMatches(looking, { kind: "GAZE_DEVIATION", severity: "WARNING" })).toBe(true);
    expect(pictureMatches(looking, { kind: "PHONE_DETECTED", severity: "all" })).toBe(false);
    expect(pictureMatches(looking, { kind: "all", severity: "CRITICAL" })).toBe(false);
    expect(pictureMatches(undefined, { kind: "all", severity: "all" })).toBe(true);
    expect(pictureMatches(undefined, { kind: "GAZE_DEVIATION", severity: "all" })).toBe(false);
  });
});
