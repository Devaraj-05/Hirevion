import { describe, expect, it } from "vitest";
import type { Question } from "../native/commands";
import { questionLine, questionSize } from "./question";

const ask = (index: number, text: string): Question => ({
  id: `q-${index}`,
  index,
  text,
  type: "technical",
  time_limit_seconds: null,
  workspace: "none",
  languages: [],
});

describe("the pinned question (C8-42: The Question Holds Still)", () => {
  it("shows the whole question, however long, numbered from 1 (the server counts from 0)", () => {
    const long = `Describe a migration. ${"It had many careful steps. ".repeat(40)}What next?`;
    expect(questionLine(ask(0, long), null)).toEqual({
      kind: "question",
      id: "q-0",
      number: 1,
      text: long,
    });
  });

  it("says the interview is starting before the first question", () => {
    expect(questionLine(null, null)).toEqual({ kind: "starting" });
  });

  it("keeps the last question until the next one replaces it, the interviewer's goodbye included", () => {
    const last = ask(4, "What would you do differently?");
    expect(questionLine(null, last)).toMatchObject({ kind: "question", number: 5 });
    expect(questionLine(ask(5, "Any questions for us?"), last)).toMatchObject({
      number: 6,
      text: "Any questions for us?",
    });
  });

  it("is set larger the shorter it is, so it leads the screen without ever being cut", () => {
    expect(questionSize("What is a tuple?")).toBe("short");
    expect(questionSize("x".repeat(120))).toBe("short");
    expect(questionSize("x".repeat(121))).toBe("medium");
    expect(questionSize("x".repeat(320))).toBe("medium");
    expect(questionSize("x".repeat(321))).toBe("long");
  });

  it("treats a question without words as none", () => {
    expect(questionLine(ask(0, "  "), null)).toEqual({ kind: "starting" });
  });
});
