import { expect, test } from "@playwright/test";
import { samplePath, signInAs } from "./support";

test.beforeEach(async ({ context }) => {
  await signInAs(context, "recruiter");
});

test("the skip link comes first and moves focus to the content", async ({ page }) => {
  await page.goto("/jobs");
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main#main")).toBeFocused();
});

test("the sidebar is reachable with Tab", async ({ page }) => {
  await page.goto("/interviews");
  const jobs = page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Jobs" });
  for (
    let presses = 0;
    presses < 15 && !(await jobs.evaluate((link) => link === document.activeElement));
    presses++
  ) {
    await page.keyboard.press("Tab");
  }
  await expect(jobs).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/jobs$/);
});

test("the account menu opens with Enter and closes with Escape", async ({ page }) => {
  await page.goto("/jobs");
  const account = page.getByRole("button", { name: /Your account/ });
  await account.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toBeHidden();
  await expect(account).toBeFocused();
});

test("switching the language re-renders the page in it", async ({ page }) => {
  await page.goto("/jobs");
  await page.getByRole("button", { name: /Your account/ }).click();
  await page.getByRole("menuitemradio", { name: "English (United States)" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
});

test("the development role switcher keeps you on the page", async ({ page }) => {
  // A job's own page: switching to a role without Jobs refuses it in place.
  await page.goto(samplePath("/jobs/[id]"));
  await page.getByRole("button", { name: /Your account/ }).click();
  await page.getByRole("menuitemradio", { name: "Interviewer" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "You don't have access to this page",
  );
  // Interviews and Evaluation (C8-27).
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link")).toHaveCount(2);
});
