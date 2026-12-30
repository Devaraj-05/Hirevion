import { expect, type Page, test } from "@playwright/test";
import { DEV_SESSIONS } from "../../src/auth/dev-sessions";
import { ROUTES } from "../../src/auth/manifest";
import { can, type Role } from "../../src/auth/permissions";
import { sideways, violations } from "../accessibility";
import { APP } from "../support";
import { ORG_ADMIN, RECRUITER, SUPER_ADMIN, seedPassword, signedIn } from "./support";

// Every page with real records in it, against the real API (audit Q163): loaded lists, open
// dialogs, forms sent empty, in both themes, at 200 % and 400 % zoom. `pages.spec.ts` checks the
// same pages with nothing in them. What can't be opened here (a page about a finished interview)
// is checked by `hv whole-path` (e2e/whole-path), `recordings.spec.ts` and `interviews.spec.ts`.

test.describe.configure({ mode: "default", timeout: 900_000 });

const PEOPLE: { email: string; role: Role }[] = [
  { email: RECRUITER, role: "recruiter" },
  { email: ORG_ADMIN, role: "org_admin" },
  { email: SUPER_ADMIN, role: "super_admin" },
];

/** Waits until the page has what it asked for: no grey placeholder is left. */
async function loaded(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await expect(page.locator(".animate-pulse, .animate-shimmer")).toHaveCount(0, {
    timeout: 30_000,
  });
}

/** The page's own look, at the size it is now. */
async function clean(page: Page, where: string): Promise<void> {
  expect.soft(await violations(page), where).toEqual([]);
}

async function inEveryLook(page: Page, where: string): Promise<void> {
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
    await clean(page, `${where}, ${theme}`);
  }
  // 1,280 x 800 at 200 % and at 400 % (WCAG 1.4.4 and 1.4.10).
  const size = page.viewportSize() ?? { width: 1280, height: 800 };
  for (const width of [640, 320]) {
    await page.setViewportSize({ width, height: 800 });
    expect.soft(await sideways(page), `${where}, ${width} px`).toEqual([]);
    await clean(page, `${where}, ${width} px`);
  }
  await page.setViewportSize(size);
}

/** The first record of a list, for the pages about one; `tail` is a page below the record's. */
async function firstRecord(
  page: Page,
  list: string,
  link: RegExp,
  tail = "",
): Promise<string | null> {
  await page.goto(`${APP}${list}`);
  await loaded(page);
  const hrefs = await page
    .locator("main a[href]")
    .evaluateAll((links) => links.map((one) => one.getAttribute("href") ?? ""));
  const found = hrefs.map((href) => link.exec(href)?.[0]).find(Boolean);
  return found ? found + tail : null;
}

const RECORDS: Record<string, [list: string, link: RegExp, tail?: string]> = {
  "/jobs/[id]": ["/jobs", /^\/jobs\/[0-9a-f-]{36}/],
  "/jobs/[id]/compare": ["/jobs", /^\/jobs\/[0-9a-f-]{36}/, "/compare"],
  "/jobs/[id]/past-candidates": ["/jobs", /^\/jobs\/[0-9a-f-]{36}/, "/past-candidates"],
  "/recruiters/[id]": ["/recruiters", /^\/recruiters\/[0-9a-f-]{36}/],
  "/interviews/[id]/questions": ["/interviews", /^\/interviews\/[0-9a-f-]{36}\/questions/],
};

for (const person of PEOPLE) {
  test(`every page of ${person.role}, with records`, async ({ page }) => {
    await signedIn(page, person.email, seedPassword());
    const missing: string[] = [];
    let checked = 0;
    for (const route of ROUTES) {
      if (!can(DEV_SESSIONS[person.role], route.permission)) continue;
      const record = RECORDS[route.path];
      const path = record ? await firstRecord(page, ...record) : route.path;
      if (!path) {
        missing.push(route.path);
        continue;
      }
      await page.goto(`${APP}${path}`);
      await loaded(page);
      await inEveryLook(page, `${person.role} ${route.path}`);
      checked += 1;
      // The tabs of a page are pages of their own to a reader.
      const tabs = page.getByRole("main").getByRole("tab");
      for (let at = 1; at < (await tabs.count()); at++) {
        const tab = tabs.nth(at);
        const name = (await tab.textContent()) ?? String(at);
        await tab.click();
        await loaded(page);
        await inEveryLook(page, `${person.role} ${route.path} > ${name}`);
        checked += 1;
      }
    }
    console.log(
      `${person.role}: ${checked} pages and tabs, no record for ${missing.join(", ") || "none"}`,
    );
    expect(checked).toBeGreaterThan(5);
  });

  test(`every dialog ${person.role} can open`, async ({ page }) => {
    await signedIn(page, person.email, seedPassword());
    // Buttons that act instead of opening something change nothing: no write leaves the page.
    await page.route("**/api/v1/**", (request) =>
      request.request().method() === "GET" ? request.fallback() : request.abort(),
    );
    const opened: string[] = [];
    for (const route of ROUTES) {
      if (!can(DEV_SESSIONS[person.role], route.permission)) continue;
      const record = RECORDS[route.path];
      const path = record ? await firstRecord(page, ...record) : route.path;
      if (!path) continue;
      await page.goto(`${APP}${path}`);
      await loaded(page);
      const buttons = page.getByRole("main").locator("button:enabled:not([role=tab]):visible");
      const names = await buttons.evaluateAll((all) => [
        ...new Set(
          all.map((one) => (one.getAttribute("aria-label") ?? one.textContent ?? "").trim()),
        ),
      ]);
      // One of each kind: ten rows have ten "Edit" buttons.
      for (const name of names.filter(Boolean).slice(0, 12)) {
        const opener = page.getByRole("main").getByRole("button", { name, exact: true }).first();
        if (!(await opener.isVisible()) || !(await opener.isEnabled())) continue;
        await opener.focus();
        await page.keyboard.press("Enter");
        const dialog = page.locator('[role="dialog"], [role="alertdialog"]').last();
        const shown = await dialog.waitFor({ state: "visible", timeout: 700 }).then(
          () => true,
          () => false,
        );
        if (!shown) {
          // It did something else: the page is put back for the next one.
          await page.goto(`${APP}${path}`);
          await loaded(page);
          continue;
        }
        const where = `${person.role} ${route.path} > ${name}`;
        await clean(page, where);
        // The dialog holds the keyboard, and gives it back to what opened it.
        for (let presses = 0; presses < 25; presses++) await page.keyboard.press("Tab");
        expect
          .soft(
            await dialog.evaluate((box) => box.contains(document.activeElement)),
            `${where} keeps the keyboard`,
          )
          .toBe(true);
        await page.keyboard.press("Escape");
        await expect(dialog, `${where} closes with Escape`).toBeHidden();
        await expect.soft(opener, `${where} gives the focus back`).toBeFocused();
        opened.push(where);
      }
    }
    console.log(`${person.role}: ${opened.length} dialogs\n  ${opened.join("\n  ")}`);
    expect(opened.length).toBeGreaterThan(0);
  });
}

test("a form sent empty names each field that is wrong", async ({ page }) => {
  await page.goto(`${APP}/login`);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await clean(page, "sign-in, empty");
  await page.getByLabel("Email").fill("nobody@acme.example.test");
  await page.getByLabel("Password", { exact: true }).fill("not the password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.locator('[role="alert"]:not(#__next-route-announcer__)')).toBeVisible();
  await inEveryLook(page, "sign-in, refused");
  await page.context().clearCookies();
  await signedIn(page, RECRUITER, seedPassword());
  await page.goto(`${APP}/jobs`);
  await page.getByRole("button", { name: "Paste description" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Create job" }).click();
  await expect(dialog.getByText("Paste the job description first.")).toBeVisible();
  await clean(page, "new job, empty");
});
