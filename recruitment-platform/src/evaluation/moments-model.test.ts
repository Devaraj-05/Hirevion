import { describe, expect, it } from "vitest";
import type { EvidenceItem, ProctorEvent } from "@/interviews/proctoring-api";
import { groupMoments, tilesOf } from "./moments-model";

const START = Date.parse("2026-12-06T04:30:00Z");

function event(id: string, kind: string, seconds: number, extra: Partial<ProctorEvent> = {}) {
  return {
    id,
    event: kind,
    severity: "WARNING",
    source: "camera",
    started_at: new Date(START + seconds * 1000).toISOString(),
    details: {},
    review_status: "pending",
    evidence_count: 0,
    ...extra,
  } as ProctorEvent;
}

function picture(id: string, eventId: string | null, capture: string) {
  return {
    id,
    event_id: eventId,
    url: `https://files.example.test/${id}.png`,
    content_type: "image/png",
    ref: { capture },
  } as unknown as EvidenceItem;
}

const outline = (groups: ReturnType<typeof groupMoments>) =>
  groups.map((group) => [group.kind, group.severity, ...group.moments.map((moment) => moment.key)]);

describe("the interview's events with their footage", () => {
  it("puts the worst kinds first, and within a kind goes by time", () => {
    const groups = groupMoments(
      [
        event("a", "WINDOW_BLUR", 10, { severity: "INFO" }),
        event("c", "GAZE_DEVIATION", 300),
        event("b", "GAZE_DEVIATION", 100),
        event("d", "FACE_ABSENT", 50),
        event("e", "PHONE_DETECTED", 900, { severity: "CRITICAL" }),
      ],
      [],
    );
    expect(outline(groups)).toEqual([
      ["PHONE_DETECTED", "CRITICAL", "e"],
      ["FACE_ABSENT", "WARNING", "d"],
      ["GAZE_DEVIATION", "WARNING", "b", "c"],
      ["WINDOW_BLUR", "INFO", "a"],
    ]);
  });

  it("gives each event its own pictures, the screen first", () => {
    const [group] = groupMoments(
      [event("a", "GAZE_DEVIATION", 10), event("b", "GAZE_DEVIATION", 20)],
      [picture("p1", "a", "camera"), picture("p2", "a", "screen")],
    );
    const [first, second] = group?.moments ?? [];
    expect(first && tilesOf(first).map((tile) => [tile.slot, tile.picture?.item.id])).toEqual([
      ["screen", "p2"],
      ["camera", "p1"],
      ["third_eye", undefined],
    ]);
    // Nothing was taken: no tiles, rather than three empty ones.
    expect(second && tilesOf(second)).toEqual([]);
  });

  it("folds one app's repeated alerts, but not those somebody judged differently", () => {
    const blocked = (id: string, seconds: number, name: string, status = "pending") =>
      event(id, "BLOCKED_PROCESS_DETECTED", seconds, {
        details: { name },
        review_status: status as ProctorEvent["review_status"],
      });
    const [group] = groupMoments(
      [
        blocked("a", 20, "ChatGPT.exe"),
        blocked("b", 21, "ChatGPT.exe"),
        blocked("c", 22, "claude.exe"),
        blocked("d", 23, "ChatGPT.exe", "confirmed"),
        blocked("e", 200, "ChatGPT.exe"),
      ],
      [picture("p1", "a", "screen"), picture("p2", "b", "screen"), picture("p3", "b", "camera")],
    );
    expect(group?.moments.map((moment) => moment.alerts.map((alert) => alert.id))).toEqual([
      ["a", "b"],
      ["c"],
      ["d"],
      ["e"],
    ]);
    // The first alert's pictures, and from the others only a source it lacks.
    expect(group?.moments[0]?.pictures.map((one) => one.item.id)).toEqual(["p1", "p3"]);
  });

  it("keeps pictures no listed event explains, last and apart", () => {
    const groups = groupMoments(
      [event("a", "GAZE_DEVIATION", 10), event("h", "APPLICATION_OPENED", 5)],
      [
        picture("p1", null, "screen"),
        picture("p2", "h", "screen"),
        picture("p3", "gone", "camera"),
      ],
      new Set(["APPLICATION_OPENED"]),
    );
    expect(outline(groups)).toEqual([
      ["GAZE_DEVIATION", "WARNING", "a"],
      [null, "INFO", "h", "loose"],
    ]);
    // Nobody asked the other sources for a picture then, so none is called missing.
    const [, loose] = groups.at(-1)?.moments ?? [];
    expect(loose && tilesOf(loose).map((tile) => tile.picture?.item.id)).toEqual(["p1", "p3"]);
  });
});
