import { describe, expect, it } from "vitest";
import type { HelpMessage, HelpRequest, InterviewSummary } from "../native/commands";
import { askable, helpStore, newestUnread, stageOf, stillOpen } from "./live-help";

const NOW = Date.parse("2026-12-23T05:00:00Z");

const words = (id: string, sender: HelpMessage["sender"]): HelpMessage => ({
  id,
  sender,
  author: sender === "team" ? "Priya Nair" : null,
  text: `words ${id}`,
  sent_at: "2026-12-23T05:00:00Z",
});
const request = (over: Partial<HelpRequest> = {}): HelpRequest => ({
  id: "h1",
  status: "waiting",
  reason: "sound",
  created_at: "2026-12-23T04:59:00Z",
  messages: [],
  overdue: false,
  waiting_until: null,
  ...over,
});
const interview = (over: Partial<InterviewSummary> = {}): InterviewSummary => ({
  id: "iv1",
  job_title: "Backend Engineer",
  status: "invited",
  starts_at: "2026-12-23T04:00:00Z",
  expires_at: "2026-12-24T04:00:00Z",
  duration_minutes: 45,
  third_eye: "off",
  proctoring_level: "standard",
  coding: false,
  attempt: "available",
  reconnect_until: null,
  ...over,
});

describe("which interviews a person can be asked about", () => {
  it("those open now, and one that was interrupted", () => {
    const list = [
      interview(),
      interview({ id: "iv2", attempt: "reconnect" }),
      interview({ id: "iv3", attempt: "not_open" }),
      interview({ id: "iv4", starts_at: "2026-12-23T06:00:00Z" }),
      interview({ id: "iv5", expires_at: "2026-12-23T04:30:00Z" }),
      interview({ id: "iv6", attempt: "elsewhere" }),
    ];
    expect(askable(list, NOW).map((one) => one.id)).toEqual(["iv1", "iv2"]);
  });
});

describe("where a request stands", () => {
  it("has nobody to wait for until someone is asked", () => {
    expect(stageOf(null, false)).toBe("ask");
  });

  it("follows the hiring team: told, seen, answered", () => {
    expect(stageOf(request(), false)).toBe("waiting");
    expect(stageOf(request({ status: "seen" }), false)).toBe("seen");
    expect(stageOf(request({ status: "answered" }), false)).toBe("answered");
  });

  it("says that the team solved it only to someone who was waiting for them", () => {
    const closed = request({ status: "closed" });
    expect(stageOf(closed, true)).toBe("solved");
    // Closed by the candidate, or before the app was opened: they may ask again.
    expect(stageOf(closed, false)).toBe("ask");
  });

  it("is asked for again only while it is open", () => {
    expect(stillOpen(request())).toBe(true);
    expect(stillOpen(request({ status: "closed" }))).toBe(false);
    expect(stillOpen(null)).toBe(false);
  });
});

describe("what the team wrote since the window was last open", () => {
  it("is the newest of theirs, never the candidate's own words", () => {
    const asked = request({
      messages: [words("1", "candidate"), words("2", "team"), words("3", "team")],
    });
    expect(newestUnread(asked, null)?.id).toBe("3");
    expect(newestUnread(asked, "2")?.id).toBe("3");
    expect(newestUnread(asked, "3")).toBeNull();
    expect(newestUnread(request({ messages: [words("1", "candidate")] }), null)).toBeNull();
    expect(newestUnread(null, null)).toBeNull();
  });
});

describe("a request survives closing the app", () => {
  const storage = () => {
    const kept = new Map<string, string>();
    return {
      getItem: (key: string) => kept.get(key) ?? null,
      setItem: (key: string, value: string) => void kept.set(key, value),
      removeItem: (key: string) => void kept.delete(key),
    } as unknown as Storage;
  };

  it("remembers which interviews wait for an answer, and nothing of what was written", () => {
    const store = helpStore(storage());
    expect(store.has("iv1")).toBe(false);
    store.set("iv1", true);
    expect(store.has("iv1")).toBe(true);
    expect(store.has("iv2")).toBe(false);
    store.set("iv1", false);
    expect(store.has("iv1")).toBe(false);
  });

  it("does without storage", () => {
    const store = helpStore(null);
    store.set("iv1", true);
    expect(store.has("iv1")).toBe(false);
  });
});
