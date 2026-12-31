import { describe, expect, it } from "vitest";
import type { Notes } from "./database";
import { openJournal } from "./journal";

const NOW = Date.parse("2027-01-01T09:00:00Z");
const DAY = 24 * 60 * 60 * 1000;
const memory = (): Notes => {
  const kept = new Map<string, unknown>();
  return {
    get: async <T>(name: string) => (kept.get(name) as T | undefined) ?? null,
    put: async (name, value) => void kept.set(name, value),
  };
};
const written = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("the browser version's log (ADR-0174)", () => {
  it("says when, on one line, without personal data", async () => {
    const journal = await openJournal(memory(), () => NOW);
    journal.note(
      "upload failed for asha@example.test\n from 203.0.113.7, token=abcdef Bearer abcdefgh1234 " +
        "at C:\\Users\\Asha Rao\\x",
    );
    const text = journal.text();
    expect(text).toMatch(/^2027-01-01T09:00:00\.000Z upload failed for \[email\]/);
    for (const secret of ["asha", "Rao", "203.0", "abcdef"]) expect(text).not.toContain(secret);
    expect(text.split("\n")).toHaveLength(1);
  });

  it("counts what repeats", async () => {
    const journal = await openJournal(null, () => NOW);
    for (let n = 0; n < 50; n += 1) journal.note("api: help failed: network");
    expect(journal.text().split("\n").at(-1)).toContain("49 more times");
  });

  it("goes on after a reload, and keeps the end of what is too long", async () => {
    const notes = memory();
    const first = await openJournal(notes, () => NOW);
    for (let n = 0; n < 2_000; n += 1) first.note(`line ${n} ${"x ".repeat(30)}`);
    await written();
    const text = (await openJournal(notes, () => NOW)).text();
    expect(text.length).toBeLessThanOrEqual(60_000);
    expect(text).toContain("line 1999");
    expect(text).toMatch(/^2027/);
  });

  it("drops what is older than a week", async () => {
    const notes = memory();
    (await openJournal(notes, () => NOW)).note("an old problem");
    await written();
    (await openJournal(notes, () => NOW + 6 * DAY)).note("a new problem");
    await written();
    const text = (await openJournal(notes, () => NOW + 8 * DAY)).text();
    expect(text).toContain("a new problem");
    expect(text).not.toContain("an old problem");
  });

  it("works where nothing may be kept", async () => {
    const refuses: Notes = {
      get: () => Promise.reject(new Error("refused")),
      put: () => Promise.reject(new Error("refused")),
    };
    const journal = await openJournal(refuses, () => NOW);
    journal.note("still here");
    await written();
    expect(journal.text()).toContain("still here");
  });
});
