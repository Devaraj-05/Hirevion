import { expect, test } from "@playwright/test";
import {
  acceptInvitation,
  confirmPassword,
  formAlert,
  inviteRecruiter,
  newSignedInAdmin,
  nextCode,
  ORG_ADMIN,
  passSecondStep,
  rememberSecret,
  seedPassword,
  signedIn,
  signIn,
  uniqueEmail,
} from "./support";

// Two-step sign-in against the real API (D4-1, ADR-0086). Each test changes its own fresh
// account, so the seeded users stay as they are.

test("a recruiter sets it up in Account, then signs in with a code, and turns it off", async ({
  page,
  browser,
}) => {
  await signedIn(page, ORG_ADMIN, seedPassword());
  const email = uniqueEmail("totp");
  await inviteRecruiter(page, email, { stepUp: true });
  const recruiter = await acceptInvitation(browser, email);
  const mine = recruiter.page;

  await mine.goto("/account");
  await expect(mine.getByText("Signing in needs only your password.")).toBeVisible();
  await mine.getByRole("button", { name: "Set up" }).click();
  await confirmPassword(mine, recruiter.password);
  await expect(mine.getByRole("img", { name: "QR code for your authenticator app" })).toBeVisible();
  rememberSecret(email, (await mine.locator("code").first().textContent()) ?? "");
  await mine.getByLabel("Verification code").fill(await nextCode(email));
  await mine.getByRole("button", { name: "Turn on" }).click();
  await expect(mine.getByRole("heading", { name: "Save your recovery codes" })).toBeVisible();
  await mine.getByRole("button", { name: "Done" }).click();
  await expect(mine.getByText("10 recovery codes left.")).toBeVisible();

  // Turning it on ended every session but this one; the next sign-in asks for a code.
  await recruiter.context.clearCookies();
  await mine.goto("/login");
  await signIn(mine, email, recruiter.password);
  await expect(mine.getByLabel("Verification code")).toBeVisible();
  await passSecondStep(mine, email);
  await expect(mine.getByRole("heading", { level: 1 })).toHaveText("Jobs");

  await mine.goto("/account");
  await mine.getByRole("button", { name: "Turn off" }).click();
  await mine
    .getByRole("dialog", { name: "Turn off two-step verification?" })
    .getByRole("button", { name: "Turn off" })
    .click();
  await confirmPassword(mine, recruiter.password);
  await expect(mine.getByText("Signing in needs only your password.")).toBeVisible();
  await recruiter.context.close();
});

test("an admin must set it up at sign-in, and a recovery code works once", async ({
  page,
  context,
}) => {
  // A new Platform admin: two-step sign-in is always required, so the first sign-in sets it up.
  const { email, password } = await newSignedInAdmin(page);
  await page.goto("/account");
  await expect(
    page.getByText(/^Your organi[sz]ation requires two-step verification for your role\.$/),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Turn off" })).toHaveCount(0);

  await page.getByRole("button", { name: "New recovery codes" }).click();
  await confirmPassword(page, password);
  const codes = page.getByRole("listitem").filter({ hasText: /^[a-z2-9]{5}-[a-z2-9]{5}$/ });
  await expect(codes).toHaveCount(10);
  const recovery = (await codes.first().textContent()) ?? "";
  await page.getByRole("button", { name: "Done" }).click();

  await context.clearCookies();
  await page.goto("/login");
  await signIn(page, email, password);
  await page.getByRole("button", { name: "Use a recovery code" }).click();
  await page.getByLabel("Recovery code").fill(recovery);
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Jobs");

  await context.clearCookies();
  await page.goto("/login");
  await signIn(page, email, password);
  await page.getByRole("button", { name: "Use a recovery code" }).click();
  await page.getByLabel("Recovery code").fill(recovery);
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(formAlert(page)).toHaveText("That code isn't right. Check it and try again.");
});
