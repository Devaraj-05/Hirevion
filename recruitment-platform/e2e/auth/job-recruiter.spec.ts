import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import {
  acceptInvitation,
  createJob,
  inviteRecruiter,
  ORG_ADMIN,
  RECRUITER,
  seedPassword,
  signedIn,
  uniqueEmail,
} from "./support";

// Whose job it is, against the real API (ADR-0172): the admin gives a job to another recruiter
// under Edit details, and a recruiter can't, neither on the page nor past it.

test("the admin gives a job to another recruiter, who then has it", async ({ page, browser }) => {
  test.setTimeout(120_000);
  await signedIn(page, ORG_ADMIN, seedPassword());
  const email = uniqueEmail("new-owner");
  const name = await inviteRecruiter(page, email, { stepUp: true });
  // Only somebody who has joined can be given a job.
  const owner = await acceptInvitation(browser, email);
  const title = `E2E Handed Over ${randomUUID().slice(0, 6)}`;
  const id = await createJob(page, { title });

  await owner.page.goto(`/jobs/${id}`);
  await expect(owner.page.getByText("This job doesn't exist, or you can't see it.")).toBeVisible();

  await page.getByRole("button", { name: "Edit details" }).click();
  const sheet = page.getByRole("dialog", { name: "Edit details" });
  const recruiter = sheet.getByRole("combobox", { name: "Recruiter", exact: true });
  await recruiter.selectOption({ label: `${name} (0 open jobs)` });
  await sheet.getByRole("button", { name: "Save changes" }).click();
  await expect(sheet).toBeHidden();
  await expect(page.getByText(`Recruiter: ${name}`)).toBeVisible();
  await page.reload();
  await expect(page.getByText(`Recruiter: ${name}`)).toBeVisible();

  await owner.page.goto(`/jobs/${id}`);
  await expect(owner.page.getByRole("heading", { level: 1, name: title })).toBeVisible();
  await owner.context.close();
});

test("a recruiter isn't offered another recruiter, and the API refuses one", async ({ page }) => {
  await signedIn(page, RECRUITER, seedPassword());
  const id = await createJob(page, { title: `E2E Kept ${randomUUID().slice(0, 6)}` });
  await page.getByRole("button", { name: "Edit details" }).click();
  const sheet = page.getByRole("dialog", { name: "Edit details" });
  await expect(sheet.getByLabel("Title")).toBeVisible();
  await expect(sheet.getByRole("combobox", { name: "Recruiter", exact: true })).toHaveCount(0);

  // Past the page: the API takes no change of recruiter from them either.
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "__Host-hv_csrf");
  const refused = await page.request.patch(`/api/v1/jobs/${id}`, {
    headers: { Origin: new URL(page.url()).origin, "X-CSRF-Token": csrf?.value ?? "" },
    data: { recruiter_id: null },
  });
  expect(refused.status()).toBe(403);
  expect(await refused.json()).toMatchObject({ code: "recruiter-admin-only" });
});
