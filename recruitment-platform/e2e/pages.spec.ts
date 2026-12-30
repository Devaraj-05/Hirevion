import { expect, test } from "@playwright/test";
import { ROUTES } from "../src/auth/manifest";
import { PORTAL_PAGES } from "../src/portal/pages";
import { pagesOnDisk, sideways, violations } from "./accessibility";
import { APP, PORTAL, samplePath, signInAs, watchForProblems } from "./support";

const sample = (path: string) =>
  samplePath(path)
    .replace("[token]", "e2e-token")
    .replace("[key]", "privacy")
    .replace("[slug]", "acme");
const recruiter = (path: string) => [
  `recruiter${path}`.replace(/\/$/, ""),
  `${APP}${sample(path)}`,
];
const portal = (path: string) => [`portal${path}`.replace(/\/$/, ""), `${PORTAL}${sample(path)}`];

/** Every page: the folder it lives in, and an address that opens it. */
const PAGES = new Map<string, string>([
  ...[
    ...ROUTES.map((route) => route.path),
    "/login",
    "/forgot-password",
    "/reset-password/[token]",
    "/set-password/[token]",
    "/verify-email/[token]",
    "/forbidden",
    "/dev/ui",
  ].map((path) => recruiter(path) as [string, string]),
  ...PORTAL_PAGES.map((page) => portal(page.path) as [string, string]),
  // The organisations' careers pages (ADR-0151), on the candidates' host.
  ...["/[slug]", "/[slug]/jobs/[id]", "/[slug]/jobs/[id]/sent", "/confirm/[token]"].map(
    (path): [string, string] => [`careers${path}`, `${PORTAL}/careers${sample(path)}`],
  ),
]);
/** Has no page of its own: it sends its visitor on. */
const SENDS_ON = ["recruiter"];

test("every page of the app is checked here", () => {
  expect(pagesOnDisk()).toEqual([...PAGES.keys(), ...SENDS_ON].sort());
});

// Every page, as the super admin (who may open them all), in both themes: no WCAG 2.2 AA
// violations, no CSP violations and no console errors (hydration errors land there too). There is
// no API here, so these are the pages with nothing in them or a failure; `auth/accessibility`
// checks them with real records.
for (const theme of ["light", "dark"] as const) {
  test.describe(`${theme} theme`, () => {
    test.beforeEach(async ({ context, page }) => {
      await signInAs(context, "super_admin");
      await page.addInitScript((value) => localStorage.setItem("hv_theme", value), theme);
    });

    for (const url of PAGES.values()) {
      test(new URL(url).host.split(".")[0] + new URL(url).pathname, async ({ page }) => {
        const problems = await watchForProblems(page);
        // An emailed link's page asks by itself whether the link still works. Without an answer
        // the browser notes a 404, sooner or later than the check below.
        await page.route("**/api/v1/portal/auth/link", (route) =>
          route.fulfill({
            json: { usable: true, email: "asha@example.test", organization: "Acme" },
          }),
        );
        await page.goto(url);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
        expect(await violations(page)).toEqual([]);
        if (theme === "light") {
          // 320 px: a 1,280 px window at 400 % zoom (WCAG 1.4.10).
          await page.setViewportSize({ width: 320, height: 640 });
          expect.soft(await sideways(page)).toEqual([]);
          expect(await violations(page)).toEqual([]);
        }
        expect(await problems()).toEqual([]);
      });
    }
  });
}
