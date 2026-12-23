import { randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { createJob, RECRUITER, seedPassword, signedIn } from "./support";

// Interviews against the real API (SP-07a, C8-25): rank a candidate, schedule their interview
// from the Ranking tab with the organisation's standard interview, and find the invitation, with
// all eight PRD §25 contents, in Mailpit.

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
// The mock AI's scripted parse (e2e/auth/ai-scripts.json) reads this resume as Meera Iyer.
const CANDIDATE = "Meera Iyer";
const EMAIL = "meera.iyer@example.test";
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
const MAILPIT = process.env.HV_MAILPIT_URL ?? "http://127.0.0.1:8025";

async function noAxeViolations(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

/** The invitation for this run's job (earlier runs invited the same candidate to others). */
async function invitationText(to: string, job: string): Promise<string> {
  for (let attempt = 0; attempt < 75; attempt++) {
    const search = await fetch(
      `${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${to}" subject:"${job}"`)}`,
    ).then((response) => response.json() as Promise<{ messages: { ID: string }[] }>);
    const first = search.messages[0];
    if (first) {
      const body = await fetch(`${MAILPIT}/api/v1/message/${first.ID}`).then(
        (response) => response.json() as Promise<{ Text: string }>,
      );
      return body.Text.replace(/\s+/g, " ");
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  throw new Error(`no invitation reached ${to}`);
}

test("a recruiter schedules a ranked candidate's interview", async ({ page }) => {
  test.setTimeout(180_000);
  const suffix = randomUUID().slice(0, 6);
  const job = `E2E Platform Engineer ${suffix}`;
  await signedIn(page, RECRUITER, seedPassword());

  // A job with one ranked candidate.
  await createJob(page, {
    title: job,
    description: "Builds the platform's data services.",
    skills: ["Python"],
  });
  // Interviews are for open jobs only.
  await page.getByRole("button", { name: "Open job" }).click();
  await expect(page.getByText("The job is now Open.")).toBeVisible();
  await page.getByRole("link", { name: "Resumes", exact: true }).click();
  await page
    .getByRole("region", { name: "Resume uploads" })
    .getByLabel("Choose files")
    .setInputFiles({
      name: "meera-iyer.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(RESUME),
    });
  await expect(page.getByText(CANDIDATE)).toBeVisible({ timeout: 90_000 });
  // Schedule the interview from the ranking: 45 minutes, no coding, invitations now.
  await page.getByRole("link", { name: "Ranking", exact: true }).click();
  await page.getByRole("button", { name: "Rank all 1" }).click();
  await expect(page.getByText("1 resume ranked.")).toBeVisible({ timeout: 60_000 });
  await page.getByLabel(`Select ${CANDIDATE}`).check();
  await page.getByRole("button", { name: "Schedule interviews" }).click();
  const dialog = page.getByRole("dialog", { name: "Schedule an interview" });
  await dialog.getByLabel("Length").selectOption("45");
  await noAxeViolations(page);
  await dialog.getByRole("button", { name: "Schedule and invite" }).click();
  await expect(dialog.getByRole("status")).toContainText("1 interview scheduled");
  await expect(dialog.getByRole("status")).toContainText("1 invitation sent");
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(page.getByText("Invited", { exact: true }).first()).toBeVisible();

  // The job's Interviews tab follows it: invited, with the result still to give (C8-26).
  await page
    .getByRole("navigation", { name: job })
    .getByRole("link", { name: "Interviews" })
    .click();
  const row = page.getByRole("row", { name: new RegExp(CANDIDATE) });
  await expect(row).toContainText(EMAIL);
  await expect(row).toContainText("Invited");
  await expect(row.getByRole("button", { name: /Result for/ })).toHaveCount(0);
  await expect(row).toContainText("Pending");
  await noAxeViolations(page);

  // The Interviews page: the job chosen by searching, its figures and the same candidate.
  await page.goto("/interviews");
  await page.getByRole("button", { name: "Job: All jobs" }).click();
  await page.getByRole("searchbox", { name: "Search jobs" }).fill(job);
  await page
    .getByRole("group", { name: "Jobs" })
    .getByRole("button", { name: new RegExp(job) })
    .click();
  await expect(page.getByLabel("Interviews at a glance")).toContainText("Scheduled1");
  // The page opens on those awaiting a decision (C8-44); this one is still to come.
  await page.getByRole("button", { name: "All interviews" }).click();
  await expect(page.getByRole("row", { name: new RegExp(CANDIDATE) })).toContainText("Invited");
  await noAxeViolations(page);

  // The invitation, in Mailpit, with §25's eight contents and the set-password link.
  const text = await invitationText(EMAIL, job);
  for (const expected of [
    "invites you to an AI interview",
    `Role: ${job}`,
    "Duration: 45 minutes",
    "Window:",
    "/download",
    "System requirements",
    "Privacy and recording",
    "Support",
  ]) {
    expect(text).toContain(expected);
  }
  // A new account gets the set-password link; once the portal test has activated Meera's
  // account (SP-07b), the invitation tells her to sign in instead. The set-password link for a
  // new account is held exactly by test_interview_assignment.py and portal.spec.ts.
  expect(text).toMatch(/\/invitation\/|\/forgot-password/);
});
