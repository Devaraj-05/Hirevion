import { randomUUID } from "node:crypto";
import type { BrowserContext, Route } from "@playwright/test";

/**
 * The server's side of the pairing for the page tests, with the real API's rules
 * (`docs/api/contracts/third-eye.md`): a code works once and for two minutes, a new pairing
 * throws out the one before, a device secret rejoins until its pairing or the interview is over.
 * `seen` is what the interview computer is told: LiveKit's webhooks raise exactly these.
 */
export class PairingService {
  private readonly codes = new Map<string, "fresh" | "used" | "expired">();
  private readonly devices = new Map<string, { pairing: string }>();
  private readonly tokens = new Map<string, { pairing: string; valid: boolean }>();
  private current: string | null = null;
  over = false;
  /** False while the phone's network is away: every request fails, as offline. */
  online = true;
  /** Whether the second camera's picture is there, as the interview computer sees it. */
  filming = false;
  readonly seen: string[] = [];
  redeemed = 0;
  rejoined = 0;

  /** A QR code on the interview computer; opens at `/#t=<code>`. */
  code(state: "fresh" | "expired" = "fresh"): string {
    const code = randomUUID().replaceAll("-", "").padEnd(43, "x");
    this.codes.set(code, state);
    return code;
  }

  /** Every LiveKit token given so far has run out (a long lock). */
  expireTokens(): void {
    for (const token of this.tokens.values()) token.valid = false;
  }

  /** LiveKit lost the phone: its picture is gone for the interview computer. */
  lostPhone(): void {
    if (this.filming) this.seen.push("unpublish");
    this.filming = false;
  }

  async serve(context: BrowserContext): Promise<void> {
    await context.route("**/api/v1/third-eye/redeem", (route) => this.redeem(route));
    await context.route("**/api/v1/third-eye/rejoin", (route) => this.rejoin(route));
    await context.route("**/e2e/room", (route) => this.room(route));
  }

  private join(pairing: string) {
    const token = randomUUID();
    this.tokens.set(token, { pairing, valid: true });
    return {
      pairing_id: pairing,
      livekit_url: null,
      participant_token: token,
      participant_identity: `third-eye-${pairing}`,
      expires_at: new Date(Date.now() + 600_000).toISOString(),
      interview: { company: "Acme", job_title: "Backend Engineer" },
      placement: { distance_m: 1.5, angle: "side-rear", show: ["face", "hands", "desk", "screen"] },
    };
  }

  private async redeem(route: Route) {
    if (!this.online) return route.abort("internetdisconnected");
    this.redeemed += 1;
    const { token } = route.request().postDataJSON() as { token: string };
    const state = this.codes.get(token);
    if (!state) return problem(route, 404, "pairing-not-found");
    if (state !== "fresh") return problem(route, 410, `token-${state}`);
    this.codes.set(token, "used");
    this.current = randomUUID(); // the pairing before is revoked
    const device = randomUUID();
    this.devices.set(device, { pairing: this.current });
    return answer(route, { ...this.join(this.current), device_token: device });
  }

  private async rejoin(route: Route) {
    if (!this.online) return route.abort("internetdisconnected");
    this.rejoined += 1;
    const { device_token } = route.request().postDataJSON() as { device_token: string };
    const device = this.devices.get(device_token);
    if (!device) return problem(route, 404, "pairing-not-found");
    if (this.over) return problem(route, 410, "interview-over");
    if (device.pairing !== this.current) return problem(route, 410, "pairing-revoked");
    return answer(route, { ...this.join(device.pairing), device_token: null });
  }

  private async room(route: Route) {
    if (!this.online) return route.abort("internetdisconnected");
    const { action, token } = route.request().postDataJSON() as { action: string; token: string };
    const grant = this.tokens.get(token);
    if (action === "join" && (!grant?.valid || grant.pairing !== this.current)) {
      return route.fulfill({ status: 401 });
    }
    // What an older, thrown-out phone still says changes nothing.
    if (grant?.pairing === this.current) {
      this.seen.push(action);
      if (action === "publish") this.filming = true;
      if (action === "unpublish" || action === "leave") this.filming = false;
    }
    return route.fulfill({ status: 204 });
  }
}

const answer = (route: Route, body: unknown) =>
  route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });

const problem = (route: Route, status: number, code: string) =>
  route.fulfill({
    status,
    contentType: "application/problem+json",
    body: JSON.stringify({ code }),
  });
