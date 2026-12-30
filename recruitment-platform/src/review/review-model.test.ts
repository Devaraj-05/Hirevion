import { describe, expect, it } from "vitest";
import { groupByKind, kindOf, trackChoice } from "./review-model";

const event = (id: string, name: string, severity: string) => ({ id, event: name, severity });

describe("the review workspace's events, grouped by kind (C8-21)", () => {
  it("puts the worst kinds first, and equals in the order they first happened", () => {
    const groups = groupByKind([
      event("e", "FACE_ABSENT", "INFO"),
      event("a", "BLOCKED_PROCESS_DETECTED", "WARNING"),
      event("b", "GAZE_DEVIATION", "WARNING"),
      event("c", "BLOCKED_PROCESS_DETECTED", "CRITICAL"),
      event("d", "VM_DETECTED", "INFO"),
    ]);
    expect(groups.map((group) => [group.kind, group.severity, group.events.length])).toEqual([
      ["BLOCKED_PROCESS_DETECTED", "CRITICAL", 2],
      ["GAZE_DEVIATION", "WARNING", 1],
      ["FACE_ABSENT", "INFO", 1],
      ["VM_DETECTED", "INFO", 1],
    ]);
  });

  it("keeps what may be a phone apart from a phone (ADR-0112)", () => {
    const phone = (id: string, severity: string, details: Record<string, unknown>) => ({
      ...event(id, "PHONE_DETECTED", severity),
      details,
    });
    const groups = groupByKind([
      phone("a", "INFO", { sure: false }),
      phone("b", "CRITICAL", { sure: true }),
      phone("c", "INFO", { third_eye: { sure: false } }),
      phone("d", "CRITICAL", {}),
    ]);
    expect(groups.map((group) => [group.kind, group.severity, group.events.length])).toEqual([
      ["PHONE_DETECTED", "CRITICAL", 2],
      ["POSSIBLE_PHONE", "INFO", 2],
    ]);
    expect(kindOf({ event: "FACE_ABSENT", details: { sure: false } })).toBe("FACE_ABSENT");
  });

  it("calls the server's findings about the app by what was found (ADR-0115)", () => {
    const gap = (reason: string) => kindOf({ event: "TELEMETRY_GAP", details: { reason } });
    expect(gap("events_withheld")).toBe("EVENTS_WITHHELD");
    expect(gap("heartbeat")).toBe("TELEMETRY_GAP");
    const left = (details: Record<string, unknown>) =>
      kindOf({ event: "CANDIDATE_LEFT_VIEW", details });
    expect(left({ never_seen: true })).toBe("CANDIDATE_NEVER_IN_VIEW");
    expect(left({ people: 0 })).toBe("CANDIDATE_LEFT_VIEW");
  });

  it("has nothing to group when nothing happened", () => {
    expect(groupByKind([])).toEqual([]);
  });
});

describe("the player's first view", () => {
  const track = (name: string, kind: "video" | "audio", url: string | null) => ({
    track: name,
    kind,
    url,
  });

  it("opens on the first video that plays, else the first track that plays, else the first", () => {
    expect(trackChoice([track("mic", "audio", "m"), track("camera", "video", "c")])).toBe("camera");
    expect(
      trackChoice([track("camera", "video", null), track("conversation-audio-1", "audio", "a")]),
    ).toBe("conversation-audio-1");
    expect(trackChoice([track("camera", "video", null)])).toBe("camera");
    expect(trackChoice([])).toBeNull();
  });
});
