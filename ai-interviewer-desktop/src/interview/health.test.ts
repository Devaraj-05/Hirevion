import { describe, expect, it } from "vitest";
import { indicators, phoneNote, problemsOf } from "./health";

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

describe("what is wrong, for the candidate to read (ADR-0104)", () => {
  const none = { phoneLost: false, voiceFailed: false };

  it("says nothing while the services start or when all of them work", () => {
    expect(problemsOf(null, none)).toEqual([]);
    expect(problemsOf(new Set(), none)).toEqual([]);
  });

  it("names each problem once, the ones the candidate can act on first", () => {
    expect(problemsOf(new Set(["vision"]), none)).toEqual(["face"]);
    // One failed recorder is one problem, though it touches the camera, microphone and screen.
    expect(problemsOf(new Set(["recording"]), none)).toEqual(["recording"]);
    expect(
      problemsOf(new Set(["vision", "proctoring", "recording"]), {
        phoneLost: true,
        voiceFailed: true,
      }),
    ).toEqual(["voice", "phone", "recording", "checks", "face"]);
  });
});
