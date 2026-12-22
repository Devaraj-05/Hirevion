import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** Sizes in DESIGN.md are written for a 16 px root; the shared tokens' 14 px root shrank every
 * one of them by an eighth, so 12 px captions were drawn at 10.5 px (C8-44). */
function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return path.endsWith(".tsx") && !path.endsWith(".test.tsx") ? [path] : [];
  });
}

describe("text sizes", () => {
  it("draws the app at the reader's own text size", () => {
    const css = readFileSync("src/app/globals.css", "utf8");
    expect(css).toMatch(/html\s*\{[^}]*font-size:\s*100%/);
  });

  it("has no text under 12 px", () => {
    const small = sources("src").flatMap((path) =>
      [...readFileSync(path, "utf8").matchAll(/text-\[(\d*\.?\d+)(rem|px)\]/g)]
        .filter(([, size, unit]) => Number(size) * (unit === "rem" ? 16 : 1) < 12)
        .map(([found]) => `${path}: ${found}`),
    );
    expect(small).toEqual([]);
  });
});
