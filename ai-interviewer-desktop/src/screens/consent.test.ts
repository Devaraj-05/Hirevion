import { describe, expect, it } from "vitest";
import type { Briefing, ConsentPurpose } from "../native/commands";
import { answersTo, partsOf, phoneAfter } from "./consent";

const item = (purpose: ConsentPurpose, group: string, required = true) => ({
  purpose,
  group,
  required,
  text: `About ${purpose}`,
});
const NOTICE: Briefing["notice"] = {
  version: "2026-12-23",
  groups: [
    { key: "hold", title: "To hold it", text: "Why" },
    { key: "fair", title: "To check it", text: "Why" },
    { key: "record", title: "To keep it", text: "Why" },
  ],
  items: [
    item("microphone", "hold"),
    item("transcript", "hold"),
    item("camera", "fair"),
    item("third_eye", "fair", false),
    item("screen", "record"),
    item("audio", "record", false),
  ],
  rights: [],
  policies: [],
  declined: [],
};
const yes = (body: ReturnType<typeof answersTo>) =>
  body.items.filter((answer) => answer.accepted).map((answer) => answer.purpose);

describe("the consent notice as questions", () => {
  it("asks once for each purpose the interview needs, and once for each choice", () => {
    const { needed, choices } = partsOf(NOTICE);
    expect(needed.map((part) => [part.key, part.items.map((one) => one.purpose)])).toEqual([
      ["hold", ["microphone", "transcript"]],
      ["fair", ["camera"]],
      ["record", ["screen"]],
    ]);
    expect(choices.map((choice) => choice.purpose)).toEqual(["third_eye", "audio"]);
  });

  it("doesn't ask about a purpose whose every item is a choice", () => {
    const { needed, choices } = partsOf({
      ...NOTICE,
      items: [item("microphone", "hold"), item("screen", "record", false)],
    });
    expect(needed.map((part) => part.key)).toEqual(["hold"]);
    expect(choices.map((choice) => choice.purpose)).toEqual(["screen"]);
  });

  it("answers every item, and what isn't ticked is a no", () => {
    expect(yes(answersTo(NOTICE, new Set(), new Set()))).toEqual([]);
    const body = answersTo(NOTICE, new Set(["hold", "fair", "record"]), new Set(["audio"]));
    expect(body.notice_version).toBe("2026-12-23");
    expect(body.items).toHaveLength(NOTICE.items.length);
    expect(yes(body)).toEqual(["microphone", "transcript", "camera", "screen", "audio"]);
  });

  it("never takes agreeing to a purpose as agreeing to its optional item", () => {
    expect(yes(answersTo(NOTICE, new Set(["record"]), new Set()))).toEqual(["screen"]);
  });
});

describe("the phone step after the answer", () => {
  it("goes when they said no, and comes back when they change their mind", () => {
    expect(phoneAfter({ third_eye: "optional", notice: NOTICE }, ["third_eye"])).toBe("off");
    expect(phoneAfter({ third_eye: "off", notice: NOTICE }, [])).toBe("optional");
    expect(phoneAfter({ third_eye: "required", notice: NOTICE }, [])).toBe("required");
    const without = { ...NOTICE, items: [item("microphone", "hold")] };
    expect(phoneAfter({ third_eye: "off", notice: without }, [])).toBe("off");
  });
});
