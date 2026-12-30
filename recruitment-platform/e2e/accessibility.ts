import { readdirSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

/** What Hirevion holds itself to (PRD §94): WCAG 2.2, levels A and AA. No rule is switched off. */
export const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** What axe finds wrong on the page as it is now, one line per rule with the first places. */
export async function violations(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  return results.violations.map((found) => {
    const places = found.nodes.slice(0, 3).map((node) => node.target.join(" "));
    return `${found.id} (${found.nodes.length}×): ${found.help}: ${places.join(" | ")}`;
  });
}

/** What sticks out of the window sideways (WCAG 1.4.10): nothing, when the page fits. Content
 * that scrolls inside its own box, as a wide table does, is allowed to. */
export async function sideways(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const room = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth <= room + 1) return [];
    const scrolls = (element: Element | null): boolean =>
      element !== null &&
      element !== document.documentElement &&
      (["auto", "scroll", "hidden", "clip"].includes(getComputedStyle(element).overflowX) ||
        scrolls(element.parentElement));
    return [...document.body.querySelectorAll("*")]
      .filter((element) => {
        const box = element.getBoundingClientRect();
        return box.width > 0 && box.right > room + 1 && !scrolls(element.parentElement);
      })
      .slice(0, 4)
      .map((element) => `${element.tagName.toLowerCase()}.${element.className}`.slice(0, 120))
      .concat(`scrolls to ${document.documentElement.scrollWidth} of ${room}`);
  });
}

/** The pages on disk, as the addresses their folders make: "recruiter/jobs/[id]". */
export function pagesOnDisk(): string[] {
  const app = fileURLToPath(new URL("../src/app/", import.meta.url));
  const found = (folder: string): string[] =>
    readdirSync(folder, { withFileTypes: true }).flatMap((entry) =>
      entry.isDirectory()
        ? found(join(folder, entry.name))
        : entry.name === "page.tsx"
          ? [relative(app, folder).replaceAll("\\", "/")]
          : [],
    );
  return found(app)
    .map((path) => path.replace(/\([^)]+\)\/?/g, "").replace(/\/$/, ""))
    .sort();
}
