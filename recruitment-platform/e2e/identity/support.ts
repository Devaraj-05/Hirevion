import { execFileSync } from "node:child_process";
import { test as base, expect, type Page } from "@playwright/test";
import { formAlert, nextCode, ORG_ADMIN, seedPassword } from "../auth/support";

/** Helpers for the identity suite (`uv run hv identity-e2e`, ADR-0135). */

/** A setting the command passes on. */
export function setting(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is missing: run this suite with \`uv run hv identity-e2e\``);
  return value;
}

export function docker(...args: string[]): string {
  return execFileSync("docker", args, { encoding: "utf8" }).trim();
}

/** The people's email domain, which the development organisation has verified. */
export const DOMAIN = "acme-sso.example.test";
/** The group whose members become organisation admins; every other group gives the default role. */
export const ADMINS = "hirevion-admins";
export const RECRUITERS = "hirevion-recruiters";

export interface Person {
  id: string;
  email: string;
  password: string;
}

export interface Session {
  user: { id: string; name: string; email: string };
  organization: { name: string } | null;
  roles: string[];
  sign_in: { password: boolean; sso: boolean; sso_only: boolean };
}

interface Answer {
  status: number;
  // biome-ignore lint/suspicious/noExplicitAny: each caller names what it reads.
  body: any;
}

/** One API request from the page, as its own code would send it. */
export async function api(
  page: Page,
  method: string,
  path: string,
  body?: unknown,
): Promise<Answer> {
  return page.evaluate(
    async ({ method, path, body }) => {
      const csrf = document.cookie.match(/__Host-hv_csrf=([^;]+)/)?.[1] ?? "";
      const response = await fetch(`/api/v1${path}`, {
        method,
        headers: { "X-CSRF-Token": csrf, "Content-Type": "application/json" },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      const text = await response.text();
      return { status: response.status, body: text ? JSON.parse(text) : null };
    },
    { method, path, body },
  );
}

/** Who this page is signed in as; null when nobody. */
export async function sessionOf(page: Page): Promise<Session | null> {
  const { status, body } = await api(page, "GET", "/auth/session");
  if (status === 401) return null;
  expect(status).toBe(200);
  return body as Session;
}

export interface Account {
  id: string;
  name: string;
  email: string;
  status: "invited" | "active" | "disabled";
  roles: string[];
}

/** The organisation's admin, signed in with a password and a code, who owns the settings. */
export class Admin {
  constructor(private readonly page: Page) {}

  async signIn(): Promise<void> {
    await this.page.goto("/login");
    const login = await api(this.page, "POST", "/auth/login", {
      email: ORG_ADMIN,
      password: seedPassword(),
    });
    // The password alone lets nobody in: the answer is a challenge for the code.
    const asked = login.body as { code?: string; challenge?: string };
    expect([login.status, asked.code], JSON.stringify(login.body)).toEqual([401, "mfa-required"]);
    await this.expectOk("POST", "/auth/login/mfa", {
      challenge: asked.challenge,
      code: await nextCode(ORG_ADMIN),
    });
  }

  private async expectOk(method: string, path: string, body?: unknown): Promise<Answer["body"]> {
    let answer = await api(this.page, method, path, body);
    if (answer.status === 403 && JSON.stringify(answer.body).includes("step-up-required")) {
      const confirmed = await api(this.page, "POST", "/auth/step-up", { password: seedPassword() });
      expect(confirmed.status).toBe(204);
      answer = await api(this.page, method, path, body);
    }
    expect(answer.status, `${method} ${path}: ${JSON.stringify(answer.body)}`).toBeLessThan(300);
    return answer.body;
  }

  get(path: string): Promise<Answer["body"]> {
    return this.expectOk("GET", path);
  }

  send(method: string, path: string, body?: unknown): Promise<Answer["body"]> {
    return this.expectOk(method, path, body);
  }

  /** Makes or replaces the organisation's connection: its admins group makes admins, everyone
   * else joins as a recruiter. */
  async connect(connection: Record<string, unknown>): Promise<void> {
    const roles = (await this.get("/roles")) as unknown as { id: string; key: string }[];
    const role = (key: string) => roles.find((item) => item.key === key)?.id;
    await this.send("PUT", "/organization/sso/connection", {
      default_role_id: role("recruiter"),
      role_claim: "groups",
      role_mapping: { [ADMINS]: role("org_admin") },
      ...connection,
    });
  }

  async account(email: string): Promise<Account | null> {
    const { items } = await this.get(`/users?q=${encodeURIComponent(email)}`);
    const found = items.find((item: { email: string }) => item.email === email.toLowerCase());
    if (!found) return null;
    return { ...found, roles: found.roles.map((role: { key: string }) => role.key) };
  }

  /** Why the last single sign-on was refused, as the audit log has it. */
  async lastRefusal(): Promise<{ reason: string; why: string }> {
    const { items } = await this.get("/audit-logs?action=auth.sso.failed&limit=1");
    return items[0]?.details;
  }
}

/** What the sign-in page says for each refusal. */
const SAYS = {
  failed: "Single sign-on didn't work. Try again, or ask your organisation administrator.",
  expired: "That sign-in took too long or was already used. Try again.",
  cancelled: "Single sign-on was cancelled.",
  "no-account":
    "There's no Hirevion account for you in this organisation. Ask your administrator to invite you.",
  disabled: "Your account can't sign in. Ask your administrator.",
  domain:
    "Your email address's domain isn't set up for this organisation's single sign-on. Ask your administrator.",
};

/**
 * The browser is back on the sign-in page, not signed in, told why in plain words; and the audit
 * log has the exact reason (`why`), which an admin needs and the person isn't shown.
 */
export async function expectRefused(
  page: Page,
  admin: Admin,
  reason: keyof typeof SAYS,
  why?: string | RegExp,
): Promise<void> {
  await expect(page).toHaveURL(new RegExp(`/login\\?sso=${reason}(&|$)`));
  await expect(formAlert(page)).toHaveText(SAYS[reason]);
  expect(await sessionOf(page)).toBeNull();
  if (why === undefined) return;
  const refusal = await admin.lastRefusal();
  expect(refusal).toMatchObject({ reason });
  expect(refusal.why).toMatch(why);
}

/** Types an address on the sign-in page and chooses single sign-on. */
export async function chooseSingleSignOn(
  page: Page,
  email: string,
  next = "/interviews",
): Promise<void> {
  await page.goto(`/login?next=${encodeURIComponent(next)}`);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Use single sign-on" }).click();
}

export async function signOut(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
}

/**
 * Starts a sign-in as the page does, but hands back the address the browser would be sent to, so
 * a test can change what is asked before going there.
 */
export async function startedAt(page: Page, email: string, next = "/interviews"): Promise<URL> {
  await page.goto("/login");
  const { status, body } = await api(page, "POST", "/auth/sso/start", { email, next });
  expect(status, JSON.stringify(body)).toBe(200);
  return new URL(body.redirect_url);
}

export const test = base.extend<{ freshLimits: undefined }, { admin: Admin }>({
  admin: [
    async ({ browser }, use, info) => {
      const { baseURL } = info.project.use;
      const page = await browser.newPage(baseURL ? { baseURL } : {});
      const admin = new Admin(page);
      await admin.signIn();
      await use(admin);
      await page.close();
    },
    { scope: "worker" },
  ],
  // The suite signs in far more often than anyone may from one address.
  freshLimits: [
    // biome-ignore lint/correctness/noEmptyPattern: Playwright reads the fixtures from the pattern.
    async ({}, use) => {
      const forget =
        "for _, key in ipairs(redis.call('keys', 'hv:rl:*')) do redis.call('del', key) end";
      docker("exec", setting("HV_IDENTITY_VALKEY_CONTAINER"), "valkey-cli", "eval", forget, "0");
      await use(undefined);
    },
    { auto: true },
  ],
});

export { expect };
