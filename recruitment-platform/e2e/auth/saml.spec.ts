import { expect, type Page, test } from "@playwright/test";

/**
 * SAML 2.0 single sign-on against the local Keycloak (D4-3, ADR-0100). It needs, besides the
 * sign-in suite's API: `uv run hv up --sso`, then `uv run hv sso-dev --saml`, and `hv api` run
 * with HV_SSO_ALLOW_PRIVATE=true and HV_SSO_EXTRA_ORIGINS=http://app.hirevion.localhost:3100.
 * Set HV_E2E_SAML=1. (`hv sso-dev` without `--saml` switches the connection back to OIDC.)
 */
test.skip(process.env.HV_E2E_SAML !== "1", "needs the local Keycloak by SAML (HV_E2E_SAML=1)");

// The synthetic realm's users and their shared password (infrastructure/local/keycloak).
const SSO_RECRUITER = "sso.recruiter@acme-sso.example.test";
const SSO_ADMIN = "sso.admin@acme-sso.example.test";
const REALM_PASSWORD = "dev-only-sso-password";

const nav = (page: Page) => page.getByRole("navigation", { name: "Main" });

/** Hirevion's sign-in page sends the browser to Keycloak's SAML endpoint with a request. */
async function signInBySaml(page: Page, email: string): Promise<void> {
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Use single sign-on" }).click();
  await expect(page).toHaveURL(
    /^http:\/\/127\.0\.0\.1:8180\/realms\/hirevion-dev\/protocol\/saml\?SAMLRequest=/,
  );
  // SAML has no login hint: the person types their address at the provider.
  const username = page.getByLabel(/username or email/i);
  if ((await username.inputValue()) === "") await username.fill(email);
  await page.getByLabel("Password", { exact: true }).fill(REALM_PASSWORD);
  await page.getByRole("button", { name: /sign in/i }).click();
}

test("a recruiter signs in through the SAML provider and comes back", async ({ page }) => {
  const posted: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/auth/sso/saml/")) {
      posted.push(`${request.method()} ${new URL(request.url()).pathname}`);
    }
  });
  await page.goto("/interviews");
  await expect(page).toHaveURL(/\/login\?next=%2Finterviews$/);
  await signInBySaml(page, SSO_RECRUITER);
  // Keycloak posted its answer to the ACS, and the browser finished it here.
  await expect(page).toHaveURL("/interviews");
  expect(posted).toEqual(["POST /api/v1/auth/sso/saml/acs", "GET /api/v1/auth/sso/saml/finish"]);
  await expect(nav(page).getByRole("link", { name: "Recruiters" })).toHaveCount(0);
  const session = await page.evaluate(async () => (await fetch("/api/v1/auth/session")).json());
  expect(session.sign_in).toEqual({ password: false, sso: true });
});

test("the provider's admins group makes an organisation admin", async ({ page }) => {
  await page.goto("/login");
  await signInBySaml(page, SSO_ADMIN);
  await expect(page).toHaveURL("/jobs");
  await expect(nav(page).getByRole("link", { name: "Recruiters" })).toBeVisible();
});

test("an answer finished without the browser that started it is refused", async ({ page }) => {
  await page.goto("/api/v1/auth/sso/saml/finish?state=not-a-real-state");
  await expect(page).toHaveURL(/\/login\?sso=expired/);
});
