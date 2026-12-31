import { randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { createJob, RECRUITER, seedPassword, signedIn } from "./support";

// Ranking against the real API (SP-05, C8-25), with the mock AI's scripted answers in CI.

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const RESUME = [
  "Meera Iyer",
  "meera.iyer@example.test | +91 98450 12345 | Chennai",
  "",
  "Skills",
  "Python, PostgreSQL",
  "",
  "Experience",
  "Data Engineer, Globex Analytics (2021 - present)",
  "",
].join("\n");

async function noAxeViolations(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("a recruiter ranks a job's resumes and reads why one ranks first", async ({ page }) => {
  test.setTimeout(150_000);
  await signedIn(page, RECRUITER, seedPassword());
  await createJob(page, {
    title: `E2E Data Engineer ${randomUUID().slice(0, 6)}`,
    skills: ["Python"],
  });

  await page.getByRole("link", { name: "Resumes", exact: true }).click();
  await page
    .getByRole("region", { name: "Resume uploads" })
    .getByLabel("Choose files")
    .setInputFiles({
      name: "meera-iyer.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(RESUME),
    });
  await expect(page.getByText("Meera Iyer")).toBeVisible({ timeout: 90_000 });

  await page.getByRole("link", { name: "Ranking", exact: true }).click();
  await page.getByRole("button", { name: "Rank all 1" }).click();
  await expect(page.getByText("1 resume ranked.")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Every read resume is ranked.")).toBeVisible();
  const explain = page.getByRole("button", { name: /Meera Iyer.*Explain the ranking/ });
  await expect(explain).toBeVisible({ timeout: 30_000 });
  await noAxeViolations(page);

  await explain.click();
  const sheet = page.getByRole("dialog", { name: "Why Meera Iyer ranks #1" });
  const python = sheet.getByRole("region", { name: "Skills" }).getByRole("listitem");
  await expect(python).toContainText("Shown");
  await expect(python).toContainText("“Python”"); // the resume's own word for it
  await noAxeViolations(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("cell", { name: "Not scheduled" })).toBeVisible();
});
