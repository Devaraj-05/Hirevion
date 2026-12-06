import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import {
  acceptInvitation,
  confirmPassword,
  formAlert,
  ORG_ADMIN,
  SUPER_ADMIN,
  seedPassword,
  signedIn,
  signIn,
  uniqueEmail,
} from "./support";

// Organisations and access against the real API (SP-02b). Every account a test changes is a
// fresh one it invites, so the seeded users stay as they are.

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function noAxeViolations(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}

/** Invites a recruiter from Recruiters; the first change of a session steps up. */
async function invite(page: Page, email: string, { stepUp }: { stepUp: boolean }): Promise<string> {
  // Named after the address, so each invitee is unique however many runs the database has seen.
  const name = `E2E ${email.split("@")[0]}`;
  await page.goto("/recruiters");
  await page.getByRole("button", { name: "Invite recruiter" }).click();
  const sheet = page.getByRole("dialog", { name: "Invite a recruiter" });
  await sheet.getByLabel("Name", { exact: true }).fill(name);
  await sheet.getByLabel("Work email").fill(email);
  await sheet.getByRole("button", { name: "Send invitation" }).click();
  if (stepUp) await confirmPassword(page, seedPassword());
  await expect(sheet).toBeHidden();
  return name;
}

const nav = (page: Page) => page.getByRole("navigation", { name: "Main" });

test("an organisation admin invites a recruiter, who joins and sees only their pages", async ({
  page,
  browser,
}) => {
  await signedIn(page, ORG_ADMIN, seedPassword());
  await page.goto("/recruiters");
  await expect(page.getByRole("table", { name: "Recruiters" })).toBeVisible();
  await noAxeViolations(page);
  await page.getByRole("button", { name: "Invite recruiter" }).click();
  await expect(page.getByRole("dialog", { name: "Invite a recruiter" })).toBeVisible();
  await noAxeViolations(page);
  await page.keyboard.press("Escape");

  const email = uniqueEmail("recruiter");
  await invite(page, email, { stepUp: true });

  const invitee = await acceptInvitation(browser, email);
  await expect(nav(invitee.page).getByRole("link", { name: "Jobs" })).toBeVisible();
  await expect(nav(invitee.page).getByRole("link", { name: "Recruiters" })).toHaveCount(0);
  await invitee.page.goto("/recruiters");
  await expect(invitee.page.getByText("You don't have access to this page")).toBeVisible();
  await invitee.context.close();
});

test("deactivating a recruiter ends the session they have open", async ({ page, browser }) => {
  await signedIn(page, ORG_ADMIN, seedPassword());
  const email = uniqueEmail("leaver");
  const name = await invite(page, email, { stepUp: true });
  const leaver = await acceptInvitation(browser, email);

  await page.goto("/recruiters");
  await page.getByRole("searchbox", { name: "Search recruiters" }).fill(email);
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: `Actions for ${name}` }).click();
  await page.getByRole("menuitem", { name: "Deactivate" }).click();
  const confirm = page.getByRole("dialog", { name: `Deactivate ${name}?` });
  await confirm.getByRole("button", { name: "Deactivate" }).click();
  await expect(page.getByRole("row", { name: new RegExp(name) })).toContainText("Deactivated");

  await leaver.page.goto("/jobs");
  await expect(leaver.page).toHaveURL(/\/login\?next=%2Fjobs$/);
  await leaver.context.close();
});

test("a super admin creates an organisation, then suspends and reactivates it", async ({
  page,
  browser,
}) => {
  const suffix = Date.now().toString(36);
  const name = `E2E Org ${suffix}`;
  const adminEmail = uniqueEmail("first-admin");
  await signedIn(page, SUPER_ADMIN, seedPassword());
  await page.goto("/platform/organizations");
  await page.getByRole("button", { name: "New organisation" }).click();
  const dialog = page.getByRole("dialog", { name: "New organisation" });
  await dialog.getByLabel("Name", { exact: true }).fill(name);
  await expect(dialog.getByLabel("Short name")).toHaveValue(`e2e-org-${suffix}`);
  await dialog.getByLabel("First admin's name").fill("First Admin");
  await dialog.getByLabel("First admin's email").fill(adminEmail);
  await dialog.getByRole("button", { name: "Create" }).click();
  await confirmPassword(page, seedPassword());
  await expect(dialog).toBeHidden();

  const firstAdmin = await acceptInvitation(browser, adminEmail);
  await expect(nav(firstAdmin.page).getByRole("link", { name: "Recruiters" })).toBeVisible();

  await page.getByRole("searchbox", { name: "Search by name or short name" }).fill(suffix);
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: `Actions for ${name}` }).click();
  await page.getByRole("menuitem", { name: "Suspend" }).click();
  const suspend = page.getByRole("dialog", { name: `Suspend ${name}` });
  await suspend.getByLabel("Reason").fill("End-to-end check");
  await suspend.getByRole("button", { name: "Suspend" }).click();
  await expect(suspend).toBeHidden();

  await firstAdmin.page.goto("/jobs");
  await expect(firstAdmin.page).toHaveURL(/\/login\?next=%2Fjobs$/);
  await signIn(firstAdmin.page, adminEmail, firstAdmin.password);
  await expect(formAlert(firstAdmin.page)).toHaveText("Email or password is incorrect.");

  await page.getByRole("button", { name: `Actions for ${name}` }).click();
  await page.getByRole("menuitem", { name: "Reactivate" }).click();
  await expect(page.getByRole("row", { name: new RegExp(name) })).toContainText("Active");
  await signIn(firstAdmin.page, adminEmail, firstAdmin.password);
  await expect(firstAdmin.page.getByRole("heading", { level: 1 })).toHaveText("Jobs");
  await firstAdmin.context.close();
});
