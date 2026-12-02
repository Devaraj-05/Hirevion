import { describe, expect, it } from "vitest";
import { indicators, noticeKey, phoneNote } from "./health";

describe("PRD §32's status strip during the interview", () => {
  it("says starting until the services first all start", () => {
    expect(indicators(null, null)).toEqual({
      camera: "starting",
      face: "starting",
      microphone: "starting",
      screen: "starting",
      phone: null,
    });
  });

  it("marks the parts a problem touches, and only those", () => {
    // Face tracking is its own item (C8-15): the camera itself was fine in the owner's run.
    expect(indicators(new Set(["vision"]), "connected")).toEqual({
      camera: "ok",
      face: "problem",
      microphone: "ok",
      screen: "ok",
      phone: "ok",
    });
    // The recorder holds the camera, the microphone and the screen.
    expect(indicators(new Set(["recording"]), null)).toMatchObject({
      camera: "problem",
      face: "ok",
      microphone: "problem",
      screen: "problem",
    });
  });

  it("follows the phone's camera, and leaves it out when there's none to watch", () => {
    expect(indicators(new Set(), "connecting").phone).toBe("starting");
    expect(indicators(new Set(), "disconnected").phone).toBe("problem");
    expect(indicators(new Set(), "not_required").phone).toBeNull();
    // No phone was paired (the owner's run): "Not connected", not "Needs attention".
    expect(indicators(new Set(), "not_paired").phone).toBeNull();
  });
});

describe("what the side camera's tile says (C8-15)", () => {
  it("matches the phone's state", () => {
    expect(phoneNote(null)).toBe("connecting");
    expect(phoneNote("connecting")).toBe("connecting");
    expect(phoneNote("connected")).toBe("noPicture");
    expect(phoneNote("disconnected")).toBe("lost");
    expect(phoneNote("not_paired")).toBe("notPaired");
    expect(phoneNote("not_required")).toBe("notPaired");
  });
});

describe("the notice about the checks (C8-15)", () => {
  it("names face tracking when it is the only part down, and says nothing when all work", () => {
    expect(noticeKey(null)).toBeNull();
    expect(noticeKey(new Set())).toBeNull();
    expect(noticeKey(new Set(["vision"]))).toBe("faceProblem");
    expect(noticeKey(new Set(["vision", "recording"]))).toBe("servicesProblem");
    expect(noticeKey(new Set(["proctoring"]))).toBe("servicesProblem");
  });
});
