import { describe, expect, it } from "vitest";
import { splitDuration } from "./analytics-model";

describe("splitDuration", () => {
  it("gives whole minutes and seconds", () => {
    expect(splitDuration(760_199)).toEqual({ minutes: 12, seconds: 40 });
    expect(splitDuration(59_600)).toEqual({ minutes: 1, seconds: 0 });
    expect(splitDuration(null)).toBeNull();
  });
});
