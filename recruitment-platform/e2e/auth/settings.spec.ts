import { randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { ROUTES } from "../../src/auth/manifest";
import { messages } from "../support";
import { confirmPassword, ORG_ADMIN, seedPassword, signedIn } from "./support";

// The admin's settings on the real API (ADR-0126, audit item Q39). The pages share one
// organisation's settings, so they run one after another.
test.describe.configure({ mode: "default" });

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function noAxeViolations(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  const found = results.violations.map((v) => `${page.url()} ${v.id}: ${v.nodes[0]?.html}`);
  expect(found).toEqual([]);
}

test("every settings page loads what it shows, readable by everyone", async ({ page }) => {
  test.setTimeout(240_000);
  await signedIn(page, ORG_ADMIN, seedPassword());
  const failed: string[] = [];
  page.on("response", (answer) => {
    if (answer.status() >= 400) failed.push(`${answer.status()} ${answer.url()}`);
  });
  for (const route of ROUTES.filter((one) => one.group || one.path === "/analytics")) {
    await page.goto(route.path);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      messages.routes[route.titleKey],
    );
    await page.waitForLoadState("networkidle");
    await expect(page.locator("main .animate-pulse")).toHaveCount(0);
    await noAxeViolations(page);
  }
  expect(failed).toEqual([]);
});

test("an admin changes the support address, and isn't let go with unsaved changes", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await signedIn(page, ORG_ADMIN, seedPassword());
  await page.goto("/settings/organization");
  const support = page.getByLabel("Support email");
  const address = `help-${randomUUID().slice(0, 6)}@acme.example.test`;
  const before = await support.inputValue();
  await support.fill(address);
  await page.getByRole("link", { name: "Branding" }).click();
  const leave = page.getByRole("dialog", { name: "Leave without saving?" });
  await expect(leave).toBeVisible();
  await noAxeViolations(page);
  await leave.getByText("Stay on this page").click();
  await expect(support).toHaveValue(address);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Profile saved.")).toBeVisible();
  await page.reload();
  await expect(support).toHaveValue(address);
  await support.fill(before);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Profile saved.")).toBeVisible();
  // Nothing is unsaved, so the link just goes there.
  await page.getByRole("link", { name: "Branding" }).click();
  await expect(page).toHaveURL(/\/settings\/branding$/);
});

test("an admin makes an API key that is shown once, uses it, and revokes it", async ({ page }) => {
  test.setTimeout(90_000);
  await signedIn(page, ORG_ADMIN, seedPassword());
  await page.goto("/settings/api-keys");
  const name = `E2E ${randomUUID().slice(0, 6)}`;
  await page.getByRole("button", { name: "New API key" }).click();
  const dialog = page.getByRole("dialog", { name: "New API key" });
  await dialog.getByLabel("Name (which system uses it)").fill(name);
  await dialog.getByRole("checkbox", { name: /^Jobs/ }).check();
  await dialog.getByRole("button", { name: "Create key" }).click();
  await confirmPassword(page, seedPassword());
  const shown = page.getByRole("dialog", { name: "Copy this key now" });
  await expect(shown).toBeVisible();
  const key = (await shown.getByText(/^hv_/).innerText()).trim();
  await noAxeViolations(page);
  await shown.getByText("I've stored it").click();
  await expect(page.getByText(key)).toHaveCount(0);

  const read = () =>
    page.request.get("/api/v1/public/jobs", { headers: { authorization: `Bearer ${key}` } });
  expect((await read()).status()).toBe(200);
  await page.getByRole("button", { name: `Revoke ${name}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Revoke key" }).click();
  await expect(page.getByText("Key revoked")).toBeVisible();
  expect((await read()).status()).toBe(401);
});
