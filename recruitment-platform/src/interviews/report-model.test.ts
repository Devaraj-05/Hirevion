import { describe, expect, it } from "vitest";
import { integrityLevel, scoreBand } from "./report-model";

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
