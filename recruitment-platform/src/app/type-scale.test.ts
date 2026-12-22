import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// DESIGN.md's sizes are rems of a 16 px root, and nothing is set below its 12 px caption
// (ADR-0105). The shared stylesheet's 14 px root is the desktop app's.
const SRC = join(__dirname, "..");
const SHARED = join(SRC, "../../packages/ui/src");
const CAPTION_PX = 12;

function components(folder: string): string[] {
  return readdirSync(folder, { recursive: true, encoding: "utf8" })
    .filter((file) => file.endsWith(".tsx") && !file.endsWith(".test.tsx"))
    .map((file) => join(folder, file));
}

describe("the type scale", () => {
  it("is drawn from the browser's own root size", () => {
    const css = readFileSync(join(SRC, "app/globals.css"), "utf8");
    expect(css).toMatch(/\bhtml \{[^}]*font-size: 100%;/);
  });

  it("sets no text below the caption size", () => {
    const small = [...components(SRC), ...components(SHARED)].flatMap((file) =>
      [...readFileSync(file, "utf8").matchAll(/text-\[([\d.]+)(rem|px)\]/g)]
        .filter(([, size, unit]) => Number(size) * (unit === "rem" ? 16 : 1) < CAPTION_PX)
        .map(([found]) => `${file}: ${found}`),
    );
    expect(small).toEqual([]);
  });
});
