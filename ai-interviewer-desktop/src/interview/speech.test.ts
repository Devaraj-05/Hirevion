import { describe, expect, it } from "vitest";
import { speechOf, speechWords } from "./speech";

describe("who has the floor (C8-12, ADR-0104)", () => {
  it("follows the interviewer", () => {
    expect(speechOf("speaking", "connected", false)).toBe("speaking");
    expect(speechOf("thinking", "connected", false)).toBe("thinking");
    expect(speechOf("listening", "connected", false)).toBe("listening");
  });

  it("turns to the candidate while they speak, a coding question included", () => {
    expect(speechOf("listening", "connected", true)).toBe("candidate");
    // They talk through their code while the interviewer waits for Submit.
    expect(speechOf("waiting", "connected", true)).toBe("candidate");
    // The interviewer talking over them still shows the interviewer.
    expect(speechOf("speaking", "connected", true)).toBe("speaking");
  });

  it("rests while connecting, paused, ended or without voice", () => {
    expect(speechOf("listening", "connecting", false)).toBe("connecting");
    // A dropped connection mid-interview says so, rather than looking like the start.
    expect(speechOf("speaking", "reconnecting", false)).toBe("reconnecting");
    expect(speechOf("listening", "off", true)).toBe("off");
    for (const voice of ["waiting", "paused", "ended", "error"] as const) {
      expect(speechOf(voice, "connected", false)).toBe("resting");
    }
  });
});

describe("the word beside each name", () => {
  it("tells the candidate when it is their turn", () => {
    expect(speechWords("listening", false)).toEqual({
      interviewer: "listening",
      candidate: "turn",
    });
    expect(speechWords("candidate", false).candidate).toBe("speaking");
    expect(speechWords("speaking", false).candidate).toBe("ready");
  });

  it("says the interviewer waits for the code while one is written", () => {
    expect(speechWords("resting", true)).toEqual({
      interviewer: "waitingForCode",
      candidate: "ready",
    });
    expect(speechWords("resting", false).interviewer).toBe("waiting");
  });

  it("asks for a wait while there is no connection", () => {
    expect(speechWords("reconnecting", false)).toEqual({
      interviewer: "reconnecting",
      candidate: "wait",
    });
    expect(speechWords("connecting", false).candidate).toBe("wait");
  });
});
