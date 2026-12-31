import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return path.endsWith(".tsx") && !path.endsWith(".test.tsx") ? [path] : [];
  });
}

/** Every `<input>` of `type` in the app, as `file: the tag`. */
function inputs(type: string): string[] {
  return sources("src").flatMap((path) =>
    [...readFileSync(path, "utf8").matchAll(/<input\b[\s\S]*?\/>/g)]
      .filter(([tag]) => tag.includes(`type="${type}"`))
      .map(([tag]) => `${path.replaceAll("\\", "/")}: ${tag.replace(/\s+/g, " ")}`),
  );
}

describe("what people tick", () => {
  it("boxes are the kit's, except where a form has to work without scripts", () => {
    const own = inputs("checkbox").filter(
      (found) => !found.startsWith("src/careers/application-form.tsx"),
    );
    expect(own).toEqual([]);
  });

  it("circles wear the product's blue, not the browser's", () => {
    const plain = inputs("radio").filter(
      (found) => !/\baccent-(accent|\[)/.test(found) && !found.includes("opacity-0"),
    );
    expect(plain).toEqual([]);
  });
});
