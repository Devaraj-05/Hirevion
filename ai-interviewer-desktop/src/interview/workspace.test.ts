import { describe, expect, it } from "vitest";
import { layoutOf, workspaceOf } from "./workspace";

describe("the coding column (C8-12)", () => {
  it("opens only for a coding or a design question", () => {
    expect(workspaceOf({ workspace: "code" })).toBe("code");
    expect(workspaceOf({ workspace: "whiteboard" })).toBe("notes");
    expect(workspaceOf({ workspace: "none" })).toBeNull();
    expect(workspaceOf(null)).toBeNull();
    expect(workspaceOf(undefined)).toBeNull();
  });
});

describe("layoutOf (C8-14, owner 2026-12-02)", () => {
  it("shows the coding panel only for a question that needs it", () => {
    expect(layoutOf(null)).toBe("talk");
    expect(layoutOf("notes")).toBe("notes");
    expect(layoutOf("code")).toBe("code");
  });
});
