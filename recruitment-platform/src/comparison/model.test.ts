import { describe, expect, it } from "vitest";
import { comparisonHref } from "./api";
import { chosenIn, differs, linedUp, moved } from "./model";

const id = (n: number) => `00000000-0000-4000-8000-00000000000${n}`;

describe("which candidates are compared", () => {
  it("reads them from the address, each once, at most four, and drops what is no id", () => {
    const search = new URLSearchParams(
      [id(2), "nonsense", id(1), id(2), id(3), id(4), id(5)].map((one) => ["c", one]),
    );
    expect(chosenIn(search)).toEqual([id(2), id(1), id(3), id(4)]);
  });

  it("writes the order into the address, and that names are hidden", () => {
    expect(comparisonHref("j-1", ["b", "a"])).toBe("/jobs/j-1/compare?c=b&c=a");
    expect(comparisonHref("j-1", ["b", "a"], { names: false })).toContain("names=hidden");
  });

  it("moves one a place left or right, and not off the edge", () => {
    expect(moved(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    expect(moved(["a", "b", "c"], 0, 1)).toEqual(["b", "a", "c"]);
    expect(moved(["a", "b"], 0, -1)).toEqual(["a", "b"]);
    expect(moved(["a", "b"], 1, 1)).toEqual(["a", "b"]);
  });
});

describe("rows that line up", () => {
  it("keeps every skill anybody has, once", () => {
    const sql = { key: "sql", label: "SQL" };
    const go = { key: "go", label: "Go" };
    expect(linedUp([[sql], [go, { key: "sql", label: "sql" }], []])).toEqual([sql, go]);
  });

  it("tells a difference, and never of free text", () => {
    expect(differs(["a", "a"])).toBe(false);
    expect(differs(["a", "b"])).toBe(true);
    expect(differs(null)).toBe(false);
  });
});
