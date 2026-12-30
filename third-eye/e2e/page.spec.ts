import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { givePhone, type PhoneOptions, screen } from "./fakes/phone";
import { PairingService } from "./fakes/service";

/**
 * The phone's whole journey in the engines phones use (C9): WebKit as an iPhone, Chromium as an
 * Android phone, Firefox for Android. The page is the real one; the phone's cameras, the pairing
 * service and the room are stand-ins (`fakes/`), because no engine can be told to receive a call
 * and Playwright's WebKit has no WebRTC. What every test checks is what the candidate reads, what
 * the camera does, and what the interview computer is told.
 */

/** Opens a code on a phone and waits for the guide. */
async function scan(page: Page, service: PairingService, options: PhoneOptions = {}) {
  await givePhone(page, options);
  await service.serve(page.context());
  await page.goto(`/#t=${service.code()}`);
  await expect(page.getByRole("heading", { name: "Place this phone" })).toBeVisible();
}

const startCamera = (page: Page) => page.getByRole("button", { name: "Start camera" }).click();
const status = (page: Page, state: string) => page.locator(`[data-state=${state}]`);
const filming = (page: Page) => page.evaluate(() => window.phone.filming());

async function goLive(page: Page, service: PairingService, options: PhoneOptions = {}) {
  await scan(page, service, options);
  await startCamera(page);
  await expect(status(page, "live")).toBeVisible();
  expect(service.filming).toBe(true);
}

/** The network is away: the room drops, and nothing answers. */
async function wifi(page: Page, service: PairingService, state: "off" | "on") {
  service.online = state === "on";
  if (state === "off") {
    service.lostPhone();
    await page.evaluate(() => window.room?.drop());
  } else {
    await page.evaluate(() => window.dispatchEvent(new Event("online")));
  }
}

test("a scanned code leads through the guide to a live rear camera", async ({ page }) => {
  const service = new PairingService();
  await scan(page, service);
  await expect(page.getByText("Acme · Backend Engineer")).toBeVisible();
  expect(new URL(page.url()).hash).toBe(""); // the code left the address bar
  expect(await filming(page)).toEqual([]); // no camera before the tap

  await startCamera(page);
  await expect(status(page, "live")).toHaveText("Live. The interview can see this camera.");
  expect(await filming(page)).toEqual(["environment"]);
  expect(service.seen).toEqual(["join", "publish"]);
  expect(await page.evaluate(() => window.phone.awake)).toBe(true);
});

test("a refused camera is explained for this phone, and starts once it's allowed", async ({
  page,
}, info) => {
  const service = new PairingService();
  await scan(page, service, { permission: "deny" });
  await startCamera(page);
  const blocked = page.getByRole("alert");
  await expect(blocked).toContainText("The camera is blocked");
  const advice = {
    iphone: "Tap the aA button in the address bar",
    pixel: "Tap the lock icon next to the address",
    "firefox-android": "site settings",
  }[info.project.name];
  if (advice) await expect(blocked).toContainText(advice);

  // They allow it in the settings and come back to the page: no reload, no new code.
  await screen(page, "locked");
  await page.evaluate(() => {
    window.phone.permission = "allow";
  });
  await screen(page, "unlocked");
  await expect(status(page, "live")).toBeVisible();
  expect(service.redeemed).toBe(1);
});

test("a question closed without an answer is simply asked again", async ({ page }) => {
  const service = new PairingService();
  await scan(page, service, { permission: "dismiss" });
  await startCamera(page);
  await expect(page.getByRole("alert")).toContainText("The camera isn't allowed yet");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(status(page, "live")).toBeVisible();
});

test("the wrong lens is named as it is, and switching keeps the camera published", async ({
  page,
}) => {
  const service = new PairingService();
  await goLive(page, service, { wrongLens: true });
  expect(await filming(page)).toEqual(["user"]);
  await page.getByRole("button", { name: "Use the back camera" }).click();
  await expect(page.getByRole("button", { name: "Use the front camera" })).toBeEnabled();
  expect(await filming(page)).toEqual(["environment"]); // one camera, not two
  expect(service.seen).toEqual(["join", "publish"]); // the interview never lost the picture
});

test("locking the phone lets the camera go at once, unlocking brings it back", async ({ page }) => {
  const service = new PairingService();
  await goLive(page, service);
  await screen(page, "locked");
  await expect(status(page, "paused")).toBeVisible();
  await expect.poll(() => service.filming).toBe(false);
  expect(await filming(page)).toEqual([]);
  expect(await page.evaluate(() => window.phone.awake)).toBe(false);

  await screen(page, "unlocked");
  await expect(status(page, "live")).toBeVisible();
  expect(service.filming).toBe(true);
  expect(await page.evaluate(() => window.phone.awake)).toBe(true);
  expect(await filming(page)).toEqual(["environment"]);
});

test("a lock that outlives the room's token comes back with a fresh one", async ({ page }) => {
  const service = new PairingService();
  await goLive(page, service);
  await screen(page, "locked");
  await expect(status(page, "paused")).toBeVisible();
  service.expireTokens();
  await page.evaluate(() => window.room?.drop());
  await screen(page, "unlocked");
  await expect(status(page, "live")).toBeVisible();
  expect(service.rejoined).toBe(1);
  expect(service.redeemed).toBe(1);
});

for (const how of ["ended", "muted"] as const) {
  test(`a phone call (camera ${how}) is reported, and the camera returns after it`, async ({
    page,
  }) => {
    const service = new PairingService();
    await goLive(page, service);
    await page.evaluate((kind) => window.phone.call(kind), how);
    await expect(status(page, "interrupted")).toContainText("such as a call");
    await expect.poll(() => service.filming).toBe(false);
    // The page asks again while the call lasts, and holds no camera meanwhile.
    await page.waitForTimeout(1_500);
    await expect(status(page, "interrupted")).toBeVisible();
    await page.evaluate(() => window.phone.hangUp());
    await expect(status(page, "live")).toBeVisible({ timeout: 15_000 });
    expect(service.filming).toBe(true);
    expect(await filming(page)).toEqual(["environment"]);
  });
}

test("a call after switching lens brings back the lens the candidate chose", async ({ page }) => {
  const service = new PairingService();
  await goLive(page, service);
  await page.getByRole("button", { name: "Use the front camera" }).click();
  await expect(page.getByRole("button", { name: "Use the back camera" })).toBeEnabled();
  await page.evaluate(() => window.phone.call("ended"));
  await expect(status(page, "interrupted")).toBeVisible();
  await page.evaluate(() => window.phone.hangUp());
  await expect(status(page, "live")).toBeVisible({ timeout: 15_000 });
  expect(await filming(page)).toEqual(["user"]);
});

test("the Wi-Fi going away and coming back needs nothing from the candidate", async ({ page }) => {
  const service = new PairingService();
  await goLive(page, service);
  await wifi(page, service, "off");
  await expect(status(page, "reconnecting")).toContainText("comes back by itself");
  await page.waitForTimeout(3_000); // some tries fail meanwhile
  await expect(status(page, "reconnecting")).toBeVisible();
  await wifi(page, service, "on");
  await expect(status(page, "live")).toBeVisible();
  expect(service.filming).toBe(true);
  expect(service.redeemed).toBe(1); // no new code
  expect(await filming(page)).toEqual(["environment"]);
});

test("a page opened without a network waits for it", async ({ page }) => {
  const service = new PairingService();
  service.online = false;
  await givePhone(page);
  await service.serve(page.context());
  await page.goto(`/#t=${service.code()}`);
  await expect(page.getByRole("alert")).toContainText("Trying again by itself");
  service.online = true;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByRole("heading", { name: "Place this phone" })).toBeVisible();
});

test("an expired code asks for a new one, and the new one works in the same tab", async ({
  page,
}) => {
  const service = new PairingService();
  await givePhone(page);
  await service.serve(page.context());
  await page.goto(`/#t=${service.code("expired")}`);
  await expect(page.getByRole("alert")).toContainText("This QR code has expired");
  const fresh = service.code();
  await page.evaluate((code) => {
    window.location.hash = `t=${code}`;
  }, fresh);
  await expect(page.getByRole("heading", { name: "Place this phone" })).toBeVisible();
  await startCamera(page);
  await expect(status(page, "live")).toBeVisible();
});

test("a second phone can't use the same code, and the first one stays live", async ({
  page,
  browser,
}) => {
  const service = new PairingService();
  await givePhone(page);
  await service.serve(page.context());
  const code = service.code();
  await page.goto(`/#t=${code}`);
  await startCamera(page);
  await expect(status(page, "live")).toBeVisible();

  const other = await browser.newContext();
  try {
    const second = await other.newPage();
    await givePhone(second);
    await service.serve(other);
    await second.goto(`${new URL(page.url()).origin}/#t=${code}`);
    await expect(second.getByRole("alert")).toContainText("This QR code was already used");
    expect(await filming(second)).toEqual([]);
    await expect(status(page, "live")).toBeVisible();

    // A new code moves the interview to the second phone; the first one says so and stops.
    await second.evaluate((next) => {
      window.location.hash = `t=${next}`;
    }, service.code());
    await startCamera(second);
    await expect(status(second, "live")).toBeVisible();
    await page.evaluate(() => window.room?.drop());
    await expect(page.getByRole("alert")).toContainText("Scan a new QR code");
    expect(await filming(page)).toEqual([]);
    expect(service.filming).toBe(true);
  } finally {
    await other.close();
  }
});

test("reloading the page goes back to filming without a tap or a new code", async ({ page }) => {
  const service = new PairingService();
  await goLive(page, service);
  await page.reload();
  await expect(status(page, "live")).toBeVisible();
  expect(service.redeemed).toBe(1);
  expect(await filming(page)).toEqual(["environment"]);
});

test("the end of the interview turns the camera off and says so", async ({ page }) => {
  const service = new PairingService();
  await goLive(page, service);
  service.over = true;
  await page.evaluate(() => window.room?.drop());
  await expect(page.getByRole("alert")).toContainText("The interview is over");
  expect(await filming(page)).toEqual([]);
});

test("a phone that won't stay awake is told what to change", async ({ page }) => {
  const service = new PairingService();
  await goLive(page, service, { keepsAwake: false });
  await expect(page.getByText("This phone may turn its screen off by itself")).toBeVisible();
});

test("the page fits the phone: nothing to scroll sideways", async ({ page }) => {
  const service = new PairingService();
  await scan(page, service);
  const wider = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(await wider()).toBeLessThanOrEqual(0);
  await startCamera(page);
  await expect(status(page, "live")).toBeVisible();
  expect(await wider()).toBeLessThanOrEqual(0);
});

/** WCAG 2.2, levels A and AA (PRD §94), in both themes. No rule is switched off. */
async function accessible(page: Page, where: string) {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    const { violations } = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
      .analyze();
    const found = violations.map(
      (one) =>
        `${one.id}: ${one.help}: ${one.nodes.map((node) => node.target.join(" ")).join(" | ")}`,
    );
    expect.soft(found, `${where}, ${colorScheme}`).toEqual([]);
  }
}

test("every state of the page is accessible", async ({ page }) => {
  test.slow(); // six passes of axe-core, each several seconds in Firefox on a busy computer
  const service = new PairingService();
  await scan(page, service);
  await accessible(page, "guide");
  await startCamera(page);
  await expect(status(page, "live")).toBeVisible();
  await accessible(page, "live");
  await wifi(page, service, "off");
  await expect(status(page, "live")).toBeHidden();
  await accessible(page, "no network");
  await wifi(page, service, "on");
  await expect(status(page, "live")).toBeVisible();
});

test("a page without a code, and one with an old code, are accessible", async ({ page }) => {
  const service = new PairingService();
  await givePhone(page, {});
  await service.serve(page.context());
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await accessible(page, "no code");
  await page.goto("about:blank");
  await page.goto(`/#t=${service.code("expired")}`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await accessible(page, "old code");
});
