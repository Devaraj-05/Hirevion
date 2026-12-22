import { describe, expect, it } from "vitest";
import {
  clock,
  eventOffset,
  filePosition,
  follow,
  hasRecording,
  offsetFromFile,
  SEAM_MS,
  type TrackTiming,
  timelineEnd,
} from "./sync";

const ANCHOR = "2026-10-17T10:00:00.000Z";
const at = (seconds: number) => new Date(Date.parse(ANCHOR) + seconds * 1000).toISOString();

// Three 10 s segments; the middle one is missing, so the file holds 0-10 s and 10-20 s while the
// interview's clock ran 0-10 s and 20-30 s.
const MAPPED: TrackTiming = {
  started_at: at(0),
  duration_ms: 20_000,
  timeline: {
    segments: [
      { seq: 0, started_at: at(0), duration_ms: 10_000, file_offset_ms: 0 },
      { seq: 2, started_at: at(20), duration_ms: 10_000, file_offset_ms: 10_000 },
    ],
    gaps: [{ from_seq: 1, to_seq: 1 }],
  },
};
const WHOLE: TrackTiming = { started_at: at(5), duration_ms: 60_000, timeline: null };

describe("the review player's clock", () => {
  it("turns an interview offset into a position in each track's file", () => {
    expect(filePosition(ANCHOR, 4_000, MAPPED)).toBe(4_000);
    expect(filePosition(ANCHOR, 23_000, MAPPED)).toBe(13_000); // after the gap
    // A track recorded as one file counts from when it started.
    expect(filePosition(ANCHOR, 9_000, WHOLE)).toBe(4_000);
  });

  it("has no position where a track recorded nothing", () => {
    expect(filePosition(ANCHOR, 15_000, MAPPED)).toBeNull(); // the missing segment
    expect(filePosition(ANCHOR, 31_000, MAPPED)).toBeNull(); // after the last one
    expect(filePosition(ANCHOR, 2_000, WHOLE)).toBeNull(); // before it started
    expect(filePosition(ANCHOR, 70_000, WHOLE)).toBeNull(); // after its end
  });

  it("turns a position in a file back into an interview offset", () => {
    expect(offsetFromFile(ANCHOR, 13_000, MAPPED)).toBe(23_000);
    expect(offsetFromFile(ANCHOR, 4_000, WHOLE)).toBe(9_000);
    expect(offsetFromFile(ANCHOR, 99_000, MAPPED)).toBeNull();
  });

  it("knows when no track recorded anything, so the clock can move by itself", () => {
    // WHOLE began 5 s in: at 2 s only MAPPED has something; between its segments, WHOLE does.
    expect(hasRecording(ANCHOR, 2_000, [WHOLE])).toBe(false);
    expect(hasRecording(ANCHOR, 2_000, [WHOLE, MAPPED])).toBe(true);
    expect(hasRecording(ANCHOR, 15_000, [MAPPED])).toBe(false);
    expect(hasRecording(ANCHOR, 15_000, [MAPPED, WHOLE])).toBe(true);
    expect(hasRecording(ANCHOR, 15_000, [])).toBe(false);
  });

  it("stops where a gap begins instead of jumping over it with the file", () => {
    // The file runs on from 10 s into the segment after the gap: the clock stays at 10 s, so
    // the audio that was recorded meanwhile is heard.
    expect(follow(ANCHOR, 9_900, 10_150, MAPPED)).toEqual({ at: 10_000, rests: true });
    // Inside a segment, and after the gap was crossed, the file leads as usual.
    expect(follow(ANCHOR, 4_000, 4_250, MAPPED)).toEqual({ at: 4_250, rests: false });
    expect(follow(ANCHOR, 20_000, 10_200, MAPPED)).toEqual({ at: 20_200, rests: false });
    // A jump back is a jump, not a gap.
    expect(follow(ANCHOR, 25_000, 3_000, MAPPED)).toEqual({ at: 3_000, rests: false });
  });

  it("plays on over the seam between two segments", () => {
    const seam: TrackTiming = {
      started_at: at(0),
      duration_ms: 20_000,
      timeline: {
        segments: [
          { seq: 0, started_at: at(0), duration_ms: 10_000, file_offset_ms: 0 },
          {
            seq: 1,
            started_at: at(10 + SEAM_MS / 1000),
            duration_ms: 10_000,
            file_offset_ms: 10_000,
          },
        ],
      },
    };
    expect(follow(ANCHOR, 9_900, 10_100, seam)).toEqual({ at: 10_500, rests: false });
  });

  it("hands over at a track's end, however long its file really is", () => {
    // Ended a little early, or a little late: nothing is left either way.
    expect(follow(ANCHOR, 29_800, 19_960, MAPPED, true)).toEqual({ at: 30_000, rests: true });
    expect(follow(ANCHOR, 29_800, 20_040, MAPPED, true)).toEqual({ at: 30_000, rests: true });
    expect(follow(ANCHOR, 29_800, 20_040, MAPPED)).toEqual({ at: 30_000, rests: true });
    expect(follow(ANCHOR, 64_800, 59_950, WHOLE, true)).toEqual({ at: 65_000, rests: true });
    // At its end the track has nothing more, so the next one leads.
    expect(filePosition(ANCHOR, 30_000, MAPPED)).toBeNull();
    expect(filePosition(ANCHOR, 65_000, WHOLE)).toBeNull();
  });

  it("measures an event from the interview's start", () => {
    expect(eventOffset(ANCHOR, at(150))).toBe(150_000);
    expect(eventOffset(null, at(150))).toBeNull();
    expect(eventOffset(ANCHOR, "not a time")).toBeNull();
  });

  it("ends where the last track ends", () => {
    expect(timelineEnd(ANCHOR, [MAPPED, WHOLE], 0)).toBe(65_000);
    expect(timelineEnd(ANCHOR, [], 45_000)).toBe(45_000);
  });

  it("writes a time as m:ss or h:mm:ss", () => {
    expect(clock(0)).toBe("0:00");
    expect(clock(62_400)).toBe("1:02");
    expect(clock(3_723_000)).toBe("1:02:03");
    expect(clock(-5)).toBe("0:00");
  });
});
