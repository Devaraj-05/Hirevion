import { expect, type Page, test } from "@playwright/test";
import { formAlert } from "./support";

/**
 * Single sign-on against the local Keycloak (D4-2, ADR-0087). It needs, besides the sign-in
 * suite's API: `uv run hv up --sso`, then `uv run hv sso-dev`, and `hv api` run with
 * HV_SSO_ALLOW_PRIVATE=true and HV_SSO_EXTRA_ORIGINS=http://app.hirevion.localhost:3100.
 * Set HV_E2E_SSO=1.
 */
test.skip(process.env.HV_E2E_SSO !== "1", "needs the local Keycloak (HV_E2E_SSO=1)");

// The synthetic realm's users and their shared password (infrastructure/local/keycloak).
const SSO_RECRUITER = "sso.recruiter@acme-sso.example.test";
const SSO_ADMIN = "sso.admin@acme-sso.example.test";
const REALM_PASSWORD = "dev-only-sso-password";

const nav = (page: Page) => page.getByRole("navigation", { name: "Main" });

async function startSingleSignOn(page: Page, email: string): Promise<void> {
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Use single sign-on" }).click();
}

/** Keycloak's own page: the address is already filled in from Hirevion (`login_hint`). */
async function signInAtKeycloak(page: Page, email: string): Promise<void> {
  await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:8180\/realms\/hirevion-dev\//);
  await expect(page.getByLabel("Username or email")).toHaveValue(email);
  await page.getByLabel("Password", { exact: true }).fill(REALM_PASSWORD);
  await page.getByRole("button", { name: /sign in/i }).click();
}

test("a recruiter signs in with their organisation's single sign-on and comes back", async ({
  page,
}) => {
  await page.goto("/interviews");
  await expect(page).toHaveURL(/\/login\?next=%2Finterviews$/);
  await startSingleSignOn(page, SSO_RECRUITER);
  await signInAtKeycloak(page, SSO_RECRUITER);
  // Back on this site (the provider was told this origin), not another one's.
  await expect(page).toHaveURL("/interviews");
  // Joined as a recruiter (the default role): no Recruiters page.
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(nav(page).getByRole("link", { name: "Recruiters" })).toHaveCount(0);

  await page.goto("/account");
  await expect(page.getByText(/single sign-on, so there's no Hirevion password/)).toBeVisible();
  await expect(page.getByLabel("Current password")).toHaveCount(0);
});

test("the provider's admins group makes an organisation admin", async ({ page }) => {
  await page.goto("/login");
  await startSingleSignOn(page, SSO_ADMIN);
  await signInAtKeycloak(page, SSO_ADMIN);
  // Their provider owns their two-step sign-in, so Hirevion asks for no code.
  await expect(page).toHaveURL("/jobs");
  await expect(nav(page).getByRole("link", { name: "Recruiters" })).toBeVisible();
});

test("an address whose domain has no single sign-on is told to use its password", async ({
  page,
}) => {
  await page.goto("/login");
  await startSingleSignOn(page, "someone@no-sso.example.test");
  await expect(formAlert(page)).toHaveText(
    "Single sign-on isn't set up for this email address. Sign in with your password.",
  );
});

test("an answer for a sign-in this browser didn't start is refused", async ({ page }) => {
  await page.goto("/login");
  await startSingleSignOn(page, SSO_RECRUITER);
  await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:8180\//);
  await page.goto("/api/v1/auth/sso/callback?state=not-the-real-state&code=forged");
  await expect(page).toHaveURL(/\/login\?sso=expired/);
  await expect(formAlert(page)).toHaveText(
    "That sign-in took too long or was already used. Try again.",
  );
});
