import { readdirSync, readFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Until React has loaded, the browser submits a form by itself. Without a method that is a GET,
 * which puts every field, a password included, into the address, the history and the server's logs
 * (the review of 2026-12-18, W1; seen live on the sign-in page).
 */
const ROOTS = [resolve(__dirname, ".."), resolve(__dirname, "../../../packages/ui/src")];

function sources(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return entry.name === "node_modules" ? [] : sources(path);
    return entry.name.endsWith(".tsx") && !entry.name.includes(".test.") ? [path] : [];
  });
}

/** The opening tags of every plain form: up to the `>` that isn't part of an arrow or a brace. */
function forms(source: string): string[] {
  const found: string[] = [];
  for (const { index } of source.matchAll(/<form\b/g)) {
    let depth = 0;
    let end = index;
    for (; end < source.length; end += 1) {
      const character = source[end];
      if (character === "{") depth += 1;
      else if (character === "}") depth -= 1;
      else if (character === ">" && depth === 0) break;
    }
    found.push(source.slice(index, end));
  }
  return found;
}

describe("a form sent before the page's scripts have loaded", () => {
  it("never puts its fields into the address", () => {
    const files = ROOTS.flatMap(sources);
    const all = files.flatMap((path) =>
      forms(readFileSync(path, "utf8")).map((tag) => ({
        path: relative(process.cwd(), path),
        tag,
      })),
    );
    expect(all.length).toBeGreaterThan(20);
    // A server action's form is always sent as a POST by React itself.
    const leaks = all.filter(({ tag }) => !/method="post"/.test(tag) && !/\baction=\{/.test(tag));
    expect(leaks.map(({ path }) => path)).toEqual([]);
  });
});
