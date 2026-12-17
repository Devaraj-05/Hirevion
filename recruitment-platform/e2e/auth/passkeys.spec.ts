import { type CDPSession, expect, type Page, test } from "@playwright/test";
import { confirmPassword, newSignedInAdmin } from "./support";

/**
 * Passkeys (D4-5, ADR-0102) in Chromium, with its virtual authenticator (the DevTools protocol's
 * WebAuthn domain) standing in for a phone or a laptop's screen lock. A fresh super admin keeps
 * the seeded users as they are; their two-step sign-in shows that a passkey needs no code.
 */

async function virtualAuthenticator(page: Page): Promise<{ cdp: CDPSession; id: string }> {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  return { cdp, id: authenticatorId };
}

test("a passkey added on Account signs in alone and confirms a change", async ({
  page,
  context,
}) => {
  const { password } = await newSignedInAdmin(page);
  const authenticator = await virtualAuthenticator(page);

  await page.goto("/account");
  await expect(page.getByText("You haven't added a passkey yet.")).toBeVisible();
  await page.getByRole("button", { name: "Add a passkey" }).click();
  const naming = page.getByRole("dialog", { name: "Add a passkey" });
  await naming.getByLabel("Name").fill("E2E virtual key");
  await naming.getByRole("button", { name: "Continue" }).click();
  // Adding a passkey is a sensitive change: the password confirms it first.
  await confirmPassword(page, password);
  await expect(page.getByText("E2E virtual key")).toBeVisible();
  const { credentials } = await authenticator.cdp.send("WebAuthn.getCredentials", {
    authenticatorId: authenticator.id,
  });
  expect(credentials).toHaveLength(1);
  expect(credentials[0]?.isResidentCredential).toBe(true);

  // Signed out, the passkey alone signs in: no email, no password, no authenticator code.
  await context.clearCookies();
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign in with a passkey" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Jobs");

  // Removing it is sensitive too, and the passkey itself can confirm.
  await page.goto("/account");
  await page.getByRole("button", { name: "Remove E2E virtual key" }).click();
  await page
    .getByRole("dialog", { name: "Remove E2E virtual key?" })
    .getByRole("button", { name: "Remove" })
    .click();
  const stepUp = page.getByRole("dialog", { name: "Confirm your password" });
  await stepUp.getByRole("button", { name: "Confirm with a passkey" }).click();
  await expect(page.getByText("You haven't added a passkey yet.")).toBeVisible();
});
