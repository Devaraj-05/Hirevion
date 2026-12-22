import { describe, expect, it } from "vitest";
import { pinned } from "./question";

const one = { id: "q1", text: "What is a tuple?" };
const two = { id: "q2", text: "And a list?" };

describe("the pinned question (ADR-0104)", () => {
  it("stays between questions, until the next one", () => {
    expect(pinned(null, one)).toBe(one);
    expect(pinned(one, null)).toBe(one);
    expect(pinned(one, undefined)).toBe(one);
    expect(pinned(one, two)).toBe(two);
  });

  it("isn't replaced by a question without words", () => {
    expect(pinned(one, { id: "q2", text: "  " })).toBe(one);
  });

  it("is empty before the first question", () => {
    expect(pinned(null, null)).toBeNull();
  });
});
