import { describe, expect, it } from "vitest";
import {
  audioGapMessage,
  controlMessage,
  formatClock,
  mergeState,
  parseStateMessage,
} from "./session";

const encode = (value: unknown) => new TextEncoder().encode(JSON.stringify(value));

const STATE = {
  status: "in_progress",
  remaining_seconds: 2700,
  question: null,
  voice: "waiting" as const,
  stage: "start",
  message: null,
  notice: null,
};

describe("the agent's hv.state messages", () => {
  it("reads the voice state, the question and the time left", () => {
    const patch = parseStateMessage(
      encode({
        voice: "speaking",
        question: {
          id: "q1",
          index: 1,
          text: "Hi",
          type: "technical",
          time_limit_seconds: 300,
          workspace: "none",
          languages: [],
        },
        remaining_seconds: 2600,
        notice: null,
      }),
    );
    expect(patch).toMatchObject({ voice: "speaking", remaining_seconds: 2600 });
    expect(mergeState(STATE, patch ?? {})).toMatchObject({
      voice: "speaking",
      question: { id: "q1" },
    });
  });

  it("knows until when the interview waits for help, and that it goes on", () => {
    const until = "2026-12-23T05:10:00Z";
    const waiting = parseStateMessage(encode({ voice: "paused", waiting_until: until }));
    expect(waiting).toEqual({ voice: "paused", waiting_until: until });
    expect(parseStateMessage(encode({ waiting_until: null }))).toEqual({ waiting_until: null });
    expect(parseStateMessage(encode({ interviewer_away: false }))).toEqual({
      interviewer_away: false,
    });
    expect(parseStateMessage(encode({ interviewer_away: "no" }))).toEqual({});
    // An interviewer from before live help says nothing about it.
    expect(parseStateMessage(encode({ voice: "listening" }))).toEqual({ voice: "listening" });
  });

  it("ignores malformed or unknown messages instead of crashing the screen", () => {
    expect(parseStateMessage(new TextEncoder().encode("not json"))).toBeNull();
    expect(parseStateMessage(encode({ voice: "dancing" }))).toEqual({});
    expect(parseStateMessage(encode([1, 2]))).toBeNull();
  });
});

describe("the candidate's controls (hv.control)", () => {
  it("encodes the three actions the agent understands", () => {
    expect(new TextDecoder().decode(controlMessage("need_a_moment"))).toBe(
      '{"action":"need_a_moment"}',
    );
  });
});

describe("the interview clock", () => {
  it("shows minutes and seconds, never below zero", () => {
    expect(formatClock(2700)).toBe("45:00");
    expect(formatClock(61)).toBe("01:01");
    expect(formatClock(-5)).toBe("00:00");
  });
});

describe("audioGapMessage", () => {
  it("names the gap and its seconds as the contract writes it", () => {
    expect(JSON.parse(new TextDecoder().decode(audioGapMessage(3.5)))).toEqual({
      action: "audio_gap",
      seconds: 3.5,
    });
  });
});
