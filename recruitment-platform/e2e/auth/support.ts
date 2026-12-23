import { execFileSync } from "node:child_process";
import { createHmac, randomUUID } from "node:crypto";
import { closeSync, openSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  type Browser,
  type BrowserContext,
  expect,
  type Locator,
  type Page,
} from "@playwright/test";

/** Helpers for the sign-in suite, which runs against the real API, database and Mailpit. */

const REPO = fileURLToPath(new URL("../../../", import.meta.url));
const MAILPIT = process.env.HV_MAILPIT_URL ?? "http://127.0.0.1:8025";

function fromDotEnv(name: string): string | undefined {
  try {
    const line = readFileSync(`${REPO}.env`, "utf8")
      .split(/\r?\n/)
      .find((entry) => entry.startsWith(`${name}=`));
    return line?.slice(name.length + 1).replace(/^"|"$/g, "");
  } catch {
    return undefined;
  }
}

/** The seeded users' password (`hv seed-identity`). */
export function seedPassword(): string {
  const value = process.env.HV_SEED_PASSWORD ?? fromDotEnv("HV_SEED_PASSWORD");
  if (!value) throw new Error("Set HV_SEED_PASSWORD (it is in .env) for the sign-in suite");
  return value;
}

export const RECRUITER = "recruiter@acme.example.test";

export function uniqueEmail(prefix: string): string {
  return `${prefix}-${randomUUID().slice(0, 8)}@hirevion.example.test`;
}

/** Invites a super admin through `hv create-super-admin`; returns the set-password path. */
export function inviteSuperAdmin(email: string): string {
  const uv = process.env.HV_UV ?? "uv";
  const output = execFileSync(
    uv,
    ["run", "hv", "create-super-admin", "--email", email, "--name", "E2E Admin"],
    { cwd: REPO, encoding: "utf8" },
  );
  const path = output.match(/\/set-password\/[\w-]+/)?.[0];
  if (!path) throw new Error(`no set-password link in: ${output}`);
  return path;
}

/** The path of the newest emailed link to `to` that starts with `segment` (then a token). */
export async function emailedLink(to: string, segment: string): Promise<string> {
  for (let attempt = 0; attempt < 50; attempt++) {
    const search = await fetch(
      `${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${to}"`)}`,
    ).then((response) => response.json() as Promise<{ messages: { ID: string }[] }>);
    for (const message of search.messages) {
      const body = await fetch(`${MAILPIT}/api/v1/message/${message.ID}`).then(
        (response) => response.json() as Promise<{ Text: string }>,
      );
      // Tokens are URL-safe base64, so the match ends where the token does.
      const path = body.Text.match(new RegExp(`${segment}[\\w-]+`))?.[0];
      if (path) return path;
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  throw new Error(`no ${segment} email reached ${to}`);
}

/** The page's own alert (Next's route announcer is also role="alert"). */
export function formAlert(page: Page): Locator {
  return page.locator('[role="alert"]:not(#__next-route-announcer__)');
}

export async function signIn(page: Page, email: string, password: string): Promise<void> {
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

/** A fresh super admin with a password, signed in; returns their credentials. */
export async function newSignedInAdmin(page: Page): Promise<{ email: string; password: string }> {
  const email = uniqueEmail("admin");
  const password = `first password for ${randomUUID().slice(0, 8)}`;
  await page.goto(inviteSuperAdmin(email));
  await page.getByLabel("New password", { exact: true }).fill(password);
  await page.getByLabel("Confirm the new password").fill(password);
  await page.getByRole("button", { name: "Set the password" }).click();
  await expect(page).toHaveURL(/\/login\?set=1$/);
  await signIn(page, email, password);
  await passSecondStep(page, email);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Jobs");
  return { email, password };
}

export const ORG_ADMIN = "org-admin@acme.example.test";
export const SUPER_ADMIN = "super@hirevion.example.test";

/** Answers the step-up dialog that the first sensitive change of a session opens. */
export async function confirmPassword(page: Page, password: string): Promise<void> {
  const dialog = page.getByRole("dialog", { name: "Confirm your password" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Password").fill(password);
  await dialog.getByRole("button", { name: "Confirm" }).click();
  await expect(dialog).toBeHidden();
}

/** Invites a recruiter from Recruiters; the first change of a session steps up. */
export async function inviteRecruiter(
  page: Page,
  email: string,
  { stepUp }: { stepUp: boolean },
): Promise<string> {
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

/** Signs in on a fresh page at /login and waits for Jobs, where the app lands (C8-22). */
export async function signedIn(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await signIn(page, email, password);
  await passSecondStep(page, email);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Jobs");
}

/**
 * Makes a job through the API as the signed-in user and opens its page (C8-24: the web app
 * makes jobs by uploading descriptions, which waits on the AI; most specs only need a job).
 */
export async function createJob(
  page: Page,
  job: { title: string; description?: string; skills?: string[] },
): Promise<string> {
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "__Host-hv_csrf");
  const response = await page.request.post("/api/v1/jobs", {
    headers: {
      // As the browser sends it; Playwright's own requests have none, and the API refuses that.
      Origin: new URL(page.url()).origin,
      "X-CSRF-Token": csrf?.value ?? "",
      "Idempotency-Key": randomUUID(),
    },
    data: {
      title: job.title,
      ...(job.description ? { description: job.description } : {}),
      skills: (job.skills ?? []).map((name) => ({ name, importance: "required" })),
    },
  });
  expect(response.status()).toBe(201);
  const { id } = (await response.json()) as { id: string };
  await page.goto(`/jobs/${id}`);
  await expect(page.getByRole("heading", { level: 1, name: job.title })).toBeVisible();
  return id;
}

/** The invitee, in their own browser: sets a password from the emailed link and signs in. */
export async function acceptInvitation(
  browser: Browser,
  email: string,
  landsOn = "Jobs",
): Promise<{ page: Page; context: BrowserContext; password: string }> {
  const context = await browser.newContext();
  const page = await context.newPage();
  const password = `invited password ${randomUUID().slice(0, 8)}`;
  await page.goto(await emailedLink(email, "/set-password/"));
  await page.getByLabel("New password", { exact: true }).fill(password);
  await page.getByLabel("Confirm the new password").fill(password);
  await page.getByRole("button", { name: "Set the password" }).click();
  await expect(page).toHaveURL(/\/login\?set=1$/);
  await signIn(page, email, password);
  await passSecondStep(page, email);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(landsOn);
  return { page, context, password };
}

// Two-step sign-in (D4-1, ADR-0086). Admins must use it, so the suite computes their codes: the
// seeded admins' secrets derive from the seed password (`hv totp`), and admins set up during a
// test keep theirs here, in this worker. The API accepts each step once, and two workers may
// sign the same admin in, so the steps used are shared through a locked file.

const secrets = new Map<string, Buffer>();
const STEPS = join(tmpdir(), "hirevion-e2e-totp-steps.json");
const STEPS_LOCK = `${STEPS}.lock`;
const STEP_MS = 30_000;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** A seeded admin's secret, as `hv seed-identity` derives it. */
export function seedTotpSecret(email: string): Buffer {
  return createHmac("sha256", seedPassword())
    .update(`hirevion-dev-totp:${email.trim().toLowerCase()}`)
    .digest()
    .subarray(0, 20);
}

function base32(text: string): Buffer {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const char of text.replace(/[\s=]/g, "").toUpperCase()) {
    bits += alphabet.indexOf(char).toString(2).padStart(5, "0");
  }
  const bytes: number[] = [];
  for (let at = 0; at + 8 <= bits.length; at += 8)
    bytes.push(Number.parseInt(bits.slice(at, at + 8), 2));
  return Buffer.from(bytes);
}

function codeAt(secret: Buffer, step: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", secret).update(counter).digest();
  const offset = (digest.at(-1) ?? 0) & 0x0f;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

async function withStepsLock<T>(work: () => Promise<T>): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      closeSync(openSync(STEPS_LOCK, "wx"));
      break;
    } catch {
      // A worker that died holding the lock leaves it behind; take it over after a while.
      if (attempt === 400) unlinkSync(STEPS_LOCK);
      await sleep(50);
    }
  }
  try {
    return await work();
  } finally {
    unlinkSync(STEPS_LOCK);
  }
}

/** Keeps the key a set-up showed (base32, spaces allowed), for `nextCode`. */
export function rememberSecret(email: string, key: string): void {
  secrets.set(email.trim().toLowerCase(), base32(key));
}

/** A code for `email` in a step this suite hasn't used yet (waiting for one if it must). */
export async function nextCode(email: string): Promise<string> {
  const key = email.trim().toLowerCase();
  const secret = secrets.get(key) ?? seedTotpSecret(key);
  return withStepsLock(async () => {
    let used: Record<string, number> = {};
    try {
      used = JSON.parse(readFileSync(STEPS, "utf8")) as Record<string, number>;
    } catch {
      used = {};
    }
    let now = Math.floor(Date.now() / STEP_MS);
    const step = Math.max(now, (used[key] ?? 0) + 1);
    // The API takes one step either side of its clock.
    while (step > now + 1) {
      await sleep(500);
      now = Math.floor(Date.now() / STEP_MS);
    }
    used[key] = step;
    writeFileSync(STEPS, JSON.stringify(used));
    return codeAt(secret, step);
  });
}

/**
 * After the password: answers two-step verification if the page asks for it, setting it up
 * first when the account must have it (the key is read off the page and kept for later).
 */
export async function passSecondStep(page: Page, email: string): Promise<void> {
  const code = page.getByLabel("Verification code");
  const setUp = page.getByRole("heading", { name: "Set up two-step verification" });
  const asked = code.or(setUp).first();
  await Promise.race([
    asked.waitFor(),
    page.waitForURL((url) => !url.pathname.startsWith("/login")),
  ]);
  if (!(await asked.isVisible())) return;
  if (await setUp.isVisible()) {
    const key = page.locator("section code").first();
    await expect(key).toBeVisible();
    rememberSecret(email, (await key.textContent()) ?? "");
    await code.fill(await nextCode(email));
    await page.getByRole("button", { name: "Turn on" }).click();
    await page.getByRole("button", { name: "I've saved them, continue" }).click();
    return;
  }
  // Two tests may sign in as one person at once. The API refuses a code older than the last one
  // it took, so the test whose code came second types the next one, as a person would.
  for (const last of [false, true]) {
    await code.fill(await nextCode(email));
    const [answer] = await Promise.all([
      page.waitForResponse((response) => response.url().includes("/auth/login/mfa")),
      page.getByRole("button", { name: "Verify" }).click(),
    ]);
    if (answer.ok() || last) return;
  }
}
