import type { HostKind } from "@/hosts";

/** What search engines may read: the careers pages, and nothing else of either host (ADR-0151). */
export function robotsText(kind: HostKind): string {
  const allowed =
    kind === "portal"
      ? [
          "Allow: /careers/",
          "Allow: /_next/static/",
          "Allow: /api/v1/branding/logos/",
          "Disallow: /careers/confirm/",
        ]
      : [];
  return ["User-agent: *", ...allowed, "Disallow: /", ""].join("\n");
}
