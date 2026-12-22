import { describe, expect, it } from "vitest";
import {
  isFinalSegment,
  type Line,
  latestCaption,
  SUBTITLE_MAX,
  speakerOf,
  spokenTurn,
  subtitles,
  TRANSCRIPT_MAX,
  tail,
  upsert,
} from "./transcript";

const line = (
  id: string,
  text: string,
  final = true,
  speaker: Line["speaker"] = "interviewer",
) => ({
  id,
  speaker,
  text,
  final,
});

describe("the live transcript (C8-12)", () => {
  it("writes both speakers, the candidate's own words included", () => {
    // Before C8-12 the candidate's stream was dropped; now it is shown on the right as "You".
    expect(speakerOf("agent-1", "candidate-7", undefined, [])).toBe("interviewer");
    expect(speakerOf("candidate-7", "candidate-7", undefined, [])).toBe("candidate");
    // The agent sends the candidate's transcript on its own identity, naming the candidate's
    // microphone track.
    expect(speakerOf("agent-1", "candidate-7", "TR_mic", ["TR_mic", "TR_cam"])).toBe("candidate");
  });

  it("replaces an interim line by its segment until the final words arrive", () => {
    let lines: Line[] = [];
    lines = upsert(lines, line("s1", "I built", false, "candidate"));
    lines = upsert(lines, line("s1", "I built an order  service", false, "candidate"));
    expect(lines).toEqual([line("s1", "I built an order service", false, "candidate")]);
    lines = upsert(lines, line("s1", "I built an order service on a queue.", true, "candidate"));
    expect(lines).toEqual([line("s1", "I built an order service on a queue.", true, "candidate")]);
  });

  it("never lets a late interim undo the final words", () => {
    const lines = [line("s1", "I built an order service.")];
    expect(upsert(lines, line("s1", "I built", false))).toBe(lines);
  });

  it("keeps the order lines started in, adds new segments at the end, and skips silence", () => {
    let lines: Line[] = [line("a", "Tell me about Redis.")];
    lines = upsert(lines, line("b", "Sure.", true, "candidate"));
    lines = upsert(lines, line("a", "Tell me about Redis caching."));
    expect(lines.map((one) => one.id)).toEqual(["a", "b"]);
    expect(upsert(lines, line("c", "   "))).toBe(lines);
  });

  it(`keeps the last ${TRANSCRIPT_MAX} lines`, () => {
    let lines: Line[] = [];
    for (let n = 0; n < TRANSCRIPT_MAX + 5; n += 1)
      lines = upsert(lines, line(`s${n}`, `line ${n}`));
    expect(lines).toHaveLength(TRANSCRIPT_MAX);
    expect(lines[0]?.id).toBe("s5");
  });

  it("reads LiveKit's final flag from the stream's attributes", () => {
    expect(isFinalSegment({ "lk.transcription_final": "true" })).toBe(true);
    expect(isFinalSegment({ "lk.transcription_final": "false" })).toBe(false);
    expect(isFinalSegment(undefined)).toBe(false);
  });
});

describe("subtitles (C8-14, owner 2026-12-02: no scrolling, only the latest words)", () => {
  const ai = (id: string, text: string, final = true): Line => ({
    id,
    speaker: "interviewer",
    text,
    final,
  });
  const you = (id: string, text: string, final = true): Line => ({
    id,
    speaker: "candidate",
    text,
    final,
  });

  it("shows the AI's latest turn and nothing for the candidate before they speak", () => {
    const rows = subtitles([
      you("c0", "Hello."),
      ai("a1", "Thanks."),
      ai("a2", "What is a tuple?"),
    ]);
    expect(rows.interviewer).toEqual({ text: "Thanks. What is a tuple?", final: true });
    expect(rows.candidate).toBeNull();
  });

  it("keeps the AI's question while the candidate answers, interim words included", () => {
    const rows = subtitles([ai("a1", "What is a tuple?"), you("c1", "A tuple is", false)]);
    expect(rows.interviewer?.text).toBe("What is a tuple?");
    expect(rows.candidate).toEqual({ text: "A tuple is", final: false });
  });

  it("clears the candidate's row when the AI starts its next turn", () => {
    const rows = subtitles([ai("a1", "Q1?"), you("c1", "Answer."), ai("a2", "Next,", false)]);
    expect(rows.interviewer).toEqual({ text: "Next,", final: false });
    expect(rows.candidate).toBeNull();
  });

  it("rolls older words off the front", () => {
    const long = Array.from({ length: 80 }, (_, i) => `word${i}`).join(" ");
    const row = subtitles([you("c1", long)]).candidate;
    expect(row?.text.startsWith("…")).toBe(true);
    expect(row?.text.endsWith("word79")).toBe(true);
    expect(row?.text.length ?? 0).toBeLessThanOrEqual(SUBTITLE_MAX.candidate + 1);
  });

  it("leaves short text alone", () => {
    expect(tail("Short answer.", 50)).toBe("Short answer.");
  });

  it("is empty before anyone speaks", () => {
    expect(subtitles([])).toEqual({ interviewer: null, candidate: null });
  });
});

describe("captions beside the pinned question (C8-42)", () => {
  const says = (id: string, speaker: Line["speaker"], text: string, final = true): Line => ({
    id,
    speaker,
    text,
    final,
  });

  it("reads the AI's whole turn to a screen reader, never the shortened caption", () => {
    const long = "Let me ask about replicas. ".repeat(20).trim();
    const lines = [says("c0", "candidate", "Yes."), says("a1", "interviewer", long)];
    expect(subtitles(lines).interviewer?.text.length).toBeLessThan(long.length);
    expect(spokenTurn(lines)).toBe(long);
  });

  it("waits for the AI's last words, and keeps the turn while the candidate answers", () => {
    const turn = [
      says("a1", "interviewer", "Thanks."),
      says("a2", "interviewer", "What is", false),
    ];
    expect(spokenTurn(turn)).toBe("");
    const done = [
      says("a1", "interviewer", "Thanks."),
      says("a2", "interviewer", "What is a tuple?"),
    ];
    expect(spokenTurn(done)).toBe("Thanks. What is a tuple?");
    expect(spokenTurn([...done, says("c1", "candidate", "A fixed list", false)])).toBe(
      "Thanks. What is a tuple?",
    );
    expect(spokenTurn([])).toBe("");
  });

  it("gives the coding layout's one line: the newest words of whoever spoke last", () => {
    const lines = [
      says("a1", "interviewer", "Write merge_intervals."),
      says("c1", "candidate", "I'd sort the rows first and then walk them once", false),
    ];
    expect(latestCaption(lines, 200)).toEqual({
      speaker: "candidate",
      text: "I'd sort the rows first and then walk them once",
    });
    expect(latestCaption(lines, 20)?.text).toBe("…then walk them once");
    expect(latestCaption([], 20)).toBeNull();
  });
});
