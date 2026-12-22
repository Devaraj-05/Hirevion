import { expect, test } from "@playwright/test";
import { APP, PORTAL } from "./support";

// Before React hydrates (a slow network, a script error, a CSP problem) a submit is the
// browser's own. JavaScript off is that moment for good: nothing typed may reach the address,
// where history, proxy logs and the Referer header would keep it (ADR-0105).
test.use({ javaScriptEnabled: false });

for (const [name, url] of [
  ["the recruiter app", `${APP}/login`],
  ["the candidate portal", `${PORTAL}/login`],
] as const) {
  test(`signing in to ${name} without JavaScript keeps the password out of the address`, async ({
    page,
  }) => {
    const asked: string[] = [];
    page.on("request", (request) => asked.push(request.url()));
    await page.goto(url);
    await page.getByLabel("Email").fill("someone@example.test");
    const password = page.getByLabel("Password", { exact: true });
    await password.fill("synthetic-password");

    // Submitting waits for React: Enter does nothing while the default button is disabled.
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeDisabled();
    await password.press("Enter");
    // Even a submit that gets past the button carries the fields in the body.
    await password.evaluate((input: HTMLInputElement) => input.form?.submit());
    await page.waitForLoadState();

    await expect(page).toHaveURL(url);
    expect(asked.filter((address) => /password=|synthetic/.test(address))).toEqual([]);
  });
}
