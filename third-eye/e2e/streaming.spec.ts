import { execFileSync } from "node:child_process";
import { createHmac, randomUUID } from "node:crypto";
import { expect, type Page, test } from "@playwright/test";

/**
 * The phone's camera over real WebRTC to a real LiveKit server, in Chromium (as an Android phone)
 * and Firefox with their own fake cameras. WebKit is not here: Playwright's build has no WebRTC,
 * so on an iPhone this part is tested by hand (`docs/acceptance/third-eye-phones.md`).
 *
 * It needs a LiveKit server of its own and is skipped without one; `docs/runbooks/local-dev.md`
 * ("The phone page's browser tests") starts a disposable one and sets:
 *
 * - `HV_E2E_LIVEKIT_URL` (ws://127.0.0.1:<port>), `HV_E2E_LIVEKIT_KEY`, `HV_E2E_LIVEKIT_SECRET`;
 * - `HV_E2E_LIVEKIT_CONTAINER`, the container's name, to freeze it as a lost network would.
 */
const LIVEKIT = {
  url: process.env.HV_E2E_LIVEKIT_URL ?? "",
  key: process.env.HV_E2E_LIVEKIT_KEY ?? "",
  secret: process.env.HV_E2E_LIVEKIT_SECRET ?? "",
  container: process.env.HV_E2E_LIVEKIT_CONTAINER ?? "",
};
const PAIRING_BUDGET_S = 60;

test.skip(!LIVEKIT.url || !LIVEKIT.key || !LIVEKIT.secret, "needs HV_E2E_LIVEKIT_* (a LiveKit)");

const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString("base64url");

function signed(claims: Record<string, unknown>): string {
  const now = Math.floor(Date.now() / 1000);
  const body = encode({ iss: LIVEKIT.key, nbf: now - 5, exp: now + 600, ...claims });
  const unsigned = `${encode({ alg: "HS256", typ: "JWT" })}.${body}`;
  const signature = createHmac("sha256", LIVEKIT.secret).update(unsigned).digest("base64url");
  return `${unsigned}.${signature}`;
}

/** A camera-only participant token, exactly as the API's `third_eye_token` grants it. */
const phoneToken = (room: string, identity: string) =>
  signed({
    sub: identity,
    name: "Third eye",
    video: {
      roomJoin: true,
      room,
      canPublish: true,
      canSubscribe: false,
      canPublishData: false,
      canPublishSources: ["camera"],
    },
  });

interface Participant {
  identity: string;
  tracks?: { source?: string; muted?: boolean; width?: number; height?: number }[];
}

/** One interview's room, seen from the server: what the interview computer is told. */
class Interview {
  readonly room = `iv-${randomUUID()}`;
  readonly phone = `third-eye-${randomUUID()}`;
  rejoined = 0;

  private async ask<T>(method: string, body: object): Promise<T> {
    const answer = await fetch(
      `${LIVEKIT.url.replace(/^ws/, "http")}/twirp/livekit.RoomService/${method}`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${signed({ video: { roomAdmin: true, room: this.room } })}`,
        },
        body: JSON.stringify(body),
      },
    );
    return (answer.ok ? await answer.json() : {}) as T;
  }

  /** How many camera tracks the room holds from the phone. */
  async cameras(): Promise<number> {
    const { participants = [] } = await this.ask<{ participants?: Participant[] }>(
      "ListParticipants",
      { room: this.room },
    );
    const phone = participants.find((participant) => participant.identity === this.phone);
    return (phone?.tracks ?? []).filter((track) => track.source === "CAMERA").length;
  }

  removePhone() {
    return this.ask("RemoveParticipant", { room: this.room, identity: this.phone });
  }

  private answer(device: string | null) {
    return {
      pairing_id: this.phone.replace("third-eye-", ""),
      livekit_url: LIVEKIT.url,
      participant_token: phoneToken(this.room, this.phone),
      participant_identity: this.phone,
      expires_at: new Date(Date.now() + 600_000).toISOString(),
      device_token: device,
      interview: { company: "Acme", job_title: "Backend Engineer" },
      placement: { distance_m: 1.5, angle: "side-rear", show: ["face", "hands", "desk", "screen"] },
    };
  }

  async open(page: Page): Promise<void> {
    const reply = (body: object) => ({
      contentType: "application/json",
      body: JSON.stringify(body),
    });
    await page.route("**/api/v1/third-eye/redeem", (route) =>
      route.fulfill(reply(this.answer(`device-${randomUUID()}`))),
    );
    await page.route("**/api/v1/third-eye/rejoin", (route) => {
      this.rejoined += 1;
      return route.fulfill(reply(this.answer(null)));
    });
    await page.goto(`/#t=${"c".repeat(43)}&auto=1`);
    await expect(live(page)).toBeVisible({ timeout: PAIRING_BUDGET_S * 1000 });
  }
}

const live = (page: Page) => page.locator("[data-state=live]");

const setVisibility = (page: Page, state: "hidden" | "visible") =>
  page.evaluate((value) => {
    Object.defineProperty(document, "visibilityState", { value, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  }, state);

test("pairing to a live rear camera takes under 60 s, and a lock pauses it", async ({ page }) => {
  const interview = new Interview();
  await interview.open(page);
  const pairedIn = Number.parseFloat((await page.getByTestId("paired-in").textContent()) ?? "");
  console.log(`Paired in ${pairedIn.toFixed(1)} s (budget ${PAIRING_BUDGET_S} s)`);
  expect(pairedIn).toBeLessThan(PAIRING_BUDGET_S);
  await expect.poll(() => interview.cameras()).toBe(1);

  // The phone locks: the camera leaves the room at once, then comes back.
  await setVisibility(page, "hidden");
  await expect(page.locator("[data-state=paused]")).toBeVisible();
  await expect.poll(() => interview.cameras(), { timeout: 5_000 }).toBe(0);
  await setVisibility(page, "visible");
  await expect(live(page)).toBeVisible({ timeout: 15_000 });
  await expect.poll(() => interview.cameras()).toBe(1);
});

test("a phone the server dropped joins again by itself", async ({ page }) => {
  const interview = new Interview();
  await interview.open(page);
  await expect.poll(() => interview.cameras()).toBe(1);
  await interview.removePhone();
  await expect.poll(() => interview.rejoined, { timeout: 20_000 }).toBeGreaterThan(0);
  await expect(live(page)).toBeVisible({ timeout: 20_000 });
  await expect.poll(() => interview.cameras()).toBe(1);
});

test("switching lens keeps one camera in the room", async ({ page }) => {
  const interview = new Interview();
  await interview.open(page);
  await page.getByRole("button", { name: /Use the (front|back) camera/ }).click();
  await expect(page.getByRole("button", { name: /Use the (front|back) camera/ })).toBeEnabled({
    timeout: 15_000,
  });
  await expect(live(page)).toBeVisible();
  await expect.poll(() => interview.cameras()).toBe(1);
});

test("a network lost for half a minute comes back by itself", async ({ page }) => {
  test.skip(!LIVEKIT.container, "needs HV_E2E_LIVEKIT_CONTAINER");
  test.setTimeout(180_000);
  const interview = new Interview();
  await interview.open(page);
  const docker = (action: "pause" | "unpause") =>
    execFileSync("docker", [action, LIVEKIT.container], { stdio: "pipe" });
  docker("pause");
  try {
    await expect(page.locator("[data-state=reconnecting]")).toBeVisible({ timeout: 60_000 });
    await page.waitForTimeout(30_000);
    await expect(live(page)).toBeHidden();
  } finally {
    docker("unpause");
  }
  await expect(live(page)).toBeVisible({ timeout: 60_000 });
  await expect.poll(() => interview.cameras(), { timeout: 15_000 }).toBe(1);
});
