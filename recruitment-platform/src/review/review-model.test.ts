import { describe, expect, it } from "vitest";
import { groupByKind, trackChoice } from "./review-model";

const event = (id: string, name: string, severity: string) => ({ id, event: name, severity });

describe("the review workspace's events, grouped by kind (C8-21)", () => {
  it("keeps the order kinds first happened in, with the worst severity of each", () => {
    const groups = groupByKind([
      event("a", "BLOCKED_PROCESS_DETECTED", "WARNING"),
      event("b", "GAZE_DEVIATION", "WARNING"),
      event("c", "BLOCKED_PROCESS_DETECTED", "CRITICAL"),
      event("d", "VM_DETECTED", "INFO"),
    ]);
    expect(groups.map((group) => [group.kind, group.severity, group.events.length])).toEqual([
      ["BLOCKED_PROCESS_DETECTED", "CRITICAL", 2],
      ["GAZE_DEVIATION", "WARNING", 1],
      ["VM_DETECTED", "INFO", 1],
    ]);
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
