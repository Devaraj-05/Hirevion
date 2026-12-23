import { randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { createJob, RECRUITER, seedPassword, signedIn } from "./support";

// Resumes into candidates against the real API (SP-04b). In CI the API reads resumes with the
// mock AI and its scripted answer (HV_AI_MOCK_SCRIPTS), with Azurite for the files.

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

test("a recruiter uploads a resume into a job and sees it read", async ({ page }) => {
  test.setTimeout(120_000);
  await signedIn(page, RECRUITER, seedPassword());
  await createJob(page, { title: `E2E Data Engineer ${randomUUID().slice(0, 6)}` });

  await page.getByRole("link", { name: "Resumes", exact: true }).click();
  await expect(page.getByText("Resumes you upload here are used only for this job.")).toBeVisible();
  await page
    .getByRole("region", { name: "Resume uploads" })
    .getByLabel("Choose files")
    .setInputFiles({
      name: "meera-iyer.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(RESUME),
    });
  await expect(page.getByText("Sent")).toBeVisible();
  // Read in the background: the list polls until the resume becomes a candidate.
  await expect(page.getByText("Meera Iyer")).toBeVisible({ timeout: 90_000 });
  const figures = page.getByLabel("Resumes at a glance");
  await expect(figures).toContainText("Ready");
  await noAxeViolations(page);
});
