import { describe, expect, it } from "vitest";
import { ROUTES } from "@/auth/manifest";
import inMessages from "../../messages/en-IN.json" with { type: "json" };
import usMessages from "../../messages/en-US.json" with { type: "json" };
import { indexed } from "./section-index";

// Only Platform has a section index; the admin's one page, Recruiters, is in the sidebar (C8-28).
const INDEXED = ["platform"];

describe("section indexes", () => {
  const pages = ROUTES.filter(
    (route) =>
      INDEXED.includes(route.section) && !route.detail && !INDEXED.includes(route.titleKey),
  );

  it("give every page an icon", () => {
    expect(pages.length).toBeGreaterThan(5);
    expect(pages.filter((page) => !indexed(page.titleKey)).map((p) => p.path)).toEqual([]);
  });

  it("describe every page in one line, in both languages", () => {
    for (const messages of [inMessages, usMessages]) {
      const hints = (messages as { routeHints: Record<string, string> }).routeHints;
      const missing = pages.filter((page) => !hints[page.titleKey]?.trim());
      expect(missing.map((page) => page.path)).toEqual([]);
    }
  });
});
