import { describe, expect, it } from "vitest";
import { arrange, noticeRole, type StageNotice, shownNotices } from "./notices";

const say = (kind: StageNotice["kind"], action = false): StageNotice => ({
  kind,
  text: `about ${kind}`,
  ...(action ? { action: { label: "Do it", run: () => undefined } } : {}),
});

describe("the stage's notices (C8-42: in every layout, coding included)", () => {
  it("puts what just happened first and keeps the others where they were", () => {
    const first = arrange([], ["phone"]);
    const second = arrange(first, ["phone", "reconnecting"]);
    expect(second).toEqual(["reconnecting", "phone"]);
    // Rendering again with nothing new changes nothing.
    expect(arrange(second, ["phone", "reconnecting"])).toEqual(second);
  });

  it("forgets one that is over, so it is new again when it comes back", () => {
    const gone = arrange(["reconnecting", "phone"], ["phone"]);
    expect(gone).toEqual(["phone"]);
    expect(arrange(gone, ["phone", "reconnecting"])).toEqual(["reconnecting", "phone"]);
  });

  it("shows two at most, the newest", () => {
    const all = [say("services"), say("phone"), say("look")];
    const shown = shownNotices(all, ["look", "phone", "services"]);
    expect(shown.map((one) => one.kind)).toEqual(["look", "phone"]);
  });

  it("never drops the one the candidate must press, such as Turn on sound", () => {
    const all = [say("sound", true), say("phone"), say("look")];
    const shown = shownNotices(all, ["look", "phone", "sound"]);
    expect(shown.map((one) => one.kind)).toEqual(["look", "sound"]);
  });

  it("interrupts a screen reader for a problem, and waits its turn otherwise", () => {
    expect(noticeRole("reconnecting")).toBe("status");
    expect(noticeRole("look")).toBe("status");
    // They asked for the wait themselves; the answer is what they are waiting for.
    expect(noticeRole("waiting")).toBe("status");
    expect(noticeRole("interviewer")).toBe("status");
    expect(noticeRole("answer")).toBe("alert");
    expect(noticeRole("microphone")).toBe("alert");
    expect(noticeRole("sound")).toBe("alert");
    expect(noticeRole("phone")).toBe("alert");
  });
});
