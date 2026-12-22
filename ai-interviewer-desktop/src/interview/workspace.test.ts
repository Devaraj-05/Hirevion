import { describe, expect, it } from "vitest";
import { layoutOf } from "./workspace";

describe("layoutOf (C8-14, owner 2026-12-02)", () => {
  it("opens the code area only for a coding question", () => {
    expect(layoutOf({ workspace: "code" })).toBe("code");
    expect(layoutOf({ workspace: "none" })).toBe("talk");
    expect(layoutOf(null)).toBe("talk");
    expect(layoutOf(undefined)).toBe("talk");
  });

  it("has nowhere to type for any other question (ADR-0104)", () => {
    // An older interview's design question, which once had a notes pad.
    expect(layoutOf({ workspace: "whiteboard" })).toBe("talk");
  });
});
