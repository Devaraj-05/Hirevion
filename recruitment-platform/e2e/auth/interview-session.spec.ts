import { randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { ORG_ADMIN, seedPassword, signedIn } from "./support";

// An org admin sets the FAQ the AI answers a candidate's final questions from, against the real
// API (SP-09). The interview itself, and what the team reads of it, is `hv whole-path` (ADR-0165).

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function noAxeViolations(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

test("an org admin sets the FAQ the AI answers final questions from", async ({ page }) => {
  test.setTimeout(90_000);
  const answer = `It is hybrid, three days a week (${randomUUID().slice(0, 6)}).`;
  await signedIn(page, ORG_ADMIN, seedPassword());
  await page.goto("/settings/briefing");
  await expect(page.getByRole("heading", { name: "Interview briefing", level: 1 })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Instructions for candidates" })).toBeVisible();
  await page.getByRole("button", { name: "Add a question" }).click();
  const last = await page.getByLabel(/^Question \d+$/).count();
  await page.getByLabel(`Question ${last}`).fill(`E2E: is the role remote? ${answer.slice(-8)}`);
  await page.getByLabel("Answer", { exact: true }).last().fill(answer);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Interview briefing saved")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Answer", { exact: true }).last()).toHaveValue(answer);
  await noAxeViolations(page);
  // Leave the FAQ as it was, so runs don't pile up entries.
  await page.getByRole("button", { name: `Remove question ${last}` }).click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Interview briefing saved").last()).toBeVisible();
  await expect(page.getByLabel(`Question ${last}`)).toHaveCount(0);
});
