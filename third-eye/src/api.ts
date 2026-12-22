/**
 * The phone's two calls (`docs/api/contracts/third-eye.md`): redeem the QR code's token once,
 * and rejoin with the device secret after a lock outlived the LiveKit token. Both go to this
 * page's own origin, which proxies `/api/v1/third-eye/*` to the API.
 */

import { type MessageKey, t } from "./i18n";

export interface JoinResponse {
  pairing_id: string;
  livekit_url: string | null;
  participant_token: string;
  participant_identity: string;
  expires_at: string;
  device_token: string | null;
  interview: { company: string; job_title: string };
  placement: { distance_m: number; angle: string; show: string[] };
  /** The organisation's brand (ADR-0060); absent from an older API. */
  brand?: Brand;
}

export interface Brand {
  name: string;
  accent_color: string;
  logo_url: string | null;
}

const LOGO = /^\/api\/v1\/branding\/logos\/[0-9a-f]{64}$/;
const ACCENT = /^#[0-9a-fA-F]{6}$/;

/** The brand's logo path and accent, only in the shapes the API gives (the logo is always this
 * page's own origin, which proxies it); anything else is dropped. */
export function brandOf(joined: Pick<JoinResponse, "brand">): {
  logo: string | null;
  accent: string | null;
} {
  const brand = joined.brand;
  return {
    logo: brand?.logo_url && LOGO.test(brand.logo_url) ? brand.logo_url : null,
    accent: brand?.accent_color && ACCENT.test(brand.accent_color) ? brand.accent_color : null,
  };
}

const KNOWN = new Set([
  "token-used",
  "token-expired",
  "pairing-revoked",
  "pairing-not-found",
  "interview-not-open",
  "interview-over",
]);
const message = (code: string): string =>
  KNOWN.has(code) ? t(`problem.${code}` as MessageKey) : t("problem.unavailable");
/** Codes after which retrying can't help: the phone needs a new QR code, or nothing at all. */
const FINAL = new Set([
  "token-used",
  "token-expired",
  "pairing-revoked",
  "pairing-not-found",
  "interview-over",
]);

export class PairingError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly final: boolean,
  ) {
    super(message);
    this.name = "PairingError";
  }
}

async function post(path: string, body: unknown, fetcher: typeof fetch): Promise<JoinResponse> {
  let answer: Response;
  try {
    answer = await fetcher(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      credentials: "omit",
      cache: "no-store",
    });
  } catch {
    throw new PairingError("network", t("problem.unavailable"), false);
  }
  if (answer.ok) {
    return (await answer.json()) as JoinResponse;
  }
  const problem = (await answer.json().catch(() => ({}))) as { code?: string };
  const code = problem.code ?? `http-${answer.status}`;
  throw new PairingError(code, message(code), FINAL.has(code));
}

export function redeem(
  token: string,
  userAgent: string,
  fetcher: typeof fetch = fetch,
): Promise<JoinResponse> {
  return post("/api/v1/third-eye/redeem", { token, device: { user_agent: userAgent } }, fetcher);
}

export function rejoin(deviceToken: string, fetcher: typeof fetch = fetch): Promise<JoinResponse> {
  return post("/api/v1/third-eye/rejoin", { device_token: deviceToken }, fetcher);
}

/** Whether a LiveKit token (`expires_at`) still has a minute left to join with. */
export function stillValid(expiresAt: string, now: number = Date.now()): boolean {
  const expires = Date.parse(expiresAt);
  return Number.isFinite(expires) && expires - now > 60_000;
}

/** Where to reach LiveKit: the server's address, or this page's origin (which proxies /rtc). */
export function roomUrl(livekitUrl: string | null, host: string): string {
  return livekitUrl ?? `wss://${host}`;
}
