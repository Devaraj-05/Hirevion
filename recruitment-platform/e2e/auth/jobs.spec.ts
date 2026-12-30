import { randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { RECRUITER, seedPassword, signedIn } from "./support";

// Jobs and their descriptions against the real API (SP-04a). The API reads descriptions with
// the mock AI profile in CI (HV_AI_MOCK_SCRIPTS answers jd.extract); locally it may be Gemini,
// so the checks hold for any extraction that finds something.

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const DESCRIPTION = [
  "Platform Engineer",
  "",
  "Responsibilities",
  "- Run Kubernetes clusters",
  "- Build internal tools in Python",
  "",
  "Requirements",
  "- 4+ years of Python",
  "- Experience with Kubernetes",
  "",
  "Nice to have",
  "- Go",
].join("\n");

async function noAxeViolations(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("a recruiter uploads a job description, which becomes a job that reads itself in", async ({
  page,
}) => {
  test.setTimeout(150_000);
  const title = `E2E Platform Engineer ${randomUUID().slice(0, 6)}`;
  await signedIn(page, RECRUITER, seedPassword());

  // The button asks for the files at once; the sheet then says how each is doing.
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Upload job" }).first().click();
  const sheet = page.getByRole("dialog", { name: "New jobs" });
  await (await chooser).setFiles({
    name: "platform-engineer.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(DESCRIPTION),
  });
  await noAxeViolations(page);
  // Read in the background: the sheet follows the new job until its description is read.
  const opened = sheet.getByRole("link", { name: /^Open / });
  await expect(opened).toBeVisible({ timeout: 90_000 });
  await opened.click();

  await expect(page.getByRole("group", { name: "Where this job stands" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Original file" })).toContainText(
    "platform-engineer.txt",
  );
  await noAxeViolations(page);

  await page.getByRole("button", { name: "Edit details" }).click();
  const edit = page.getByRole("dialog", { name: "Edit details" });
  await edit.getByLabel("Title").fill(title);
  await edit.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();

  await page.goto("/jobs");
  await page.getByRole("searchbox").fill(title);
  await page.getByRole("searchbox").press("Enter");
  await expect(page.getByRole("link", { name: title })).toBeVisible();
});
