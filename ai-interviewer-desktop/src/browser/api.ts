import { type DeviceKey, dpopProof } from "./crypto";
import { ApiFailure } from "./failure";

/** The page's calls to the API: JSON, a DPoP proof on each, the server's clock. */

export const CSRF_COOKIE = "__Host-hv_interview_csrf";
const PREFIX = "/api/v1";
const TIMEOUT_MS = 30_000;

export interface ApiDeps {
  /** The page's own origin: the candidate host passes on only the routes an interview needs. */
  origin: string;
  key: DeviceKey;
  fetch: typeof fetch;
  now: () => number;
  /** `document.cookie`; of the page's cookies a script can read only the CSRF one. */
  cookies: () => string;
}

export interface Call {
  body?: unknown;
  /** Raw bytes instead of JSON (the network check). */
  bytes?: Uint8Array<ArrayBuffer>;
  token?: string | null;
  /** The sign-in routes only: sends the HttpOnly cookie with the CSRF token beside it. */
  cookies?: boolean;
  /** Finishes even when the page is being closed. */
  keepalive?: boolean;
  timeoutMs?: number;
}

export function csrfToken(cookies: string): string | null {
  for (const part of cookies.split(";")) {
    const [name, ...value] = part.trim().split("=");
    if (name === CSRF_COOKIE) return value.join("=") || null;
  }
  return null;
}

/** `Retry-After` in milliseconds: seconds only, as our API sends it. */
export function retryAfter(headers: Headers): number | null {
  const seconds = Number(headers.get("retry-after") ?? Number.NaN);
  return Number.isFinite(seconds) && seconds >= 0 ? seconds * 1000 : null;
}

export class ApiClient {
  private offsetMs = 0;
  private synced: Promise<unknown> | null = null;
  private nonce: string | null = null;
  /** The last measured round trip. */
  roundTripMs = 0;

  constructor(private readonly deps: ApiDeps) {}

  /** The server's time: what proofs, recordings and events are stamped with. */
  nowMs(): number {
    return this.deps.now() + this.offsetMs;
  }

  get serverOffsetMs(): number {
    return this.offsetMs;
  }

  /** Whether there is a sign-in to restore. */
  signedInBefore(): boolean {
    return csrfToken(this.deps.cookies()) !== null;
  }

  async syncClock(): Promise<number> {
    const before = this.deps.now();
    const answer = await this.reach("GET", `${this.deps.origin}${PREFIX}/time`, {
      credentials: "omit",
    });
    const after = this.deps.now();
    const { received_at_ms: received, sent_at_ms: sent } = (await answer.json()) as {
      received_at_ms: number;
      sent_at_ms: number;
    };
    this.offsetMs = Math.round((received - before + (sent - after)) / 2);
    this.roundTripMs = Math.max(0, after - before - (sent - received));
    return this.roundTripMs;
  }

  async send<T>(method: string, path: string, call: Call = {}): Promise<T> {
    // A proof is good for a minute around the server's time, so a computer whose clock is wrong
    // must know that time first.
    this.synced ??= this.syncClock();
    try {
      await this.synced;
    } catch (error) {
      this.synced = null;
      throw error;
    }
    try {
      return await this.once<T>(method, path, call);
    } catch (error) {
      if (!(error instanceof ApiFailure)) throw error;
      const again = error.is("use-dpop-nonce") && this.nonce !== null;
      if (!again && !error.is("dpop-invalid")) throw error;
      // The computer's clock was changed meanwhile, or the server wants its number in the proof.
      if (!again) await this.syncClock();
      return this.once<T>(method, path, call);
    }
  }

  private async once<T>(method: string, path: string, call: Call): Promise<T> {
    const url = `${this.deps.origin}${PREFIX}/${path}`;
    const headers = new Headers({
      Accept: "application/json",
      DPoP: await dpopProof(this.deps.key, {
        method,
        url,
        nowMs: this.nowMs(),
        token: call.token ?? null,
        nonce: this.nonce,
      }),
    });
    if (call.token) headers.set("Authorization", `DPoP ${call.token}`);
    if (call.cookies) headers.set("X-CSRF-Token", csrfToken(this.deps.cookies()) ?? "");
    let body: BodyInit | null = null;
    if (call.bytes) {
      headers.set("Content-Type", "application/octet-stream");
      body = call.bytes;
    } else if (call.body !== undefined && call.body !== null) {
      headers.set("Content-Type", "application/json");
      body = JSON.stringify(call.body);
    }
    const answer = await this.reach(method, url, {
      headers,
      body,
      credentials: call.cookies ? "same-origin" : "omit",
      keepalive: call.keepalive ?? false,
      signal: AbortSignal.timeout(call.timeoutMs ?? TIMEOUT_MS),
    });
    this.nonce = answer.headers.get("DPoP-Nonce") ?? this.nonce;
    if (answer.status === 204) return null as T;
    const text = await answer.text().catch(() => "");
    const parsed = parse(text);
    if (answer.ok) {
      if (parsed === undefined && text !== "")
        throw new ApiFailure(answer.status, "unexpected-response");
      return (parsed ?? null) as T;
    }
    const problem = (typeof parsed === "object" && parsed !== null ? parsed : {}) as Record<
      string,
      unknown
    >;
    throw new ApiFailure(
      answer.status,
      typeof problem.code === "string" ? problem.code : `http-${answer.status}`,
      typeof problem.detail === "string" ? problem.detail : null,
      problem,
      retryAfter(answer.headers),
    );
  }

  private async reach(method: string, url: string, init: RequestInit): Promise<Response> {
    try {
      return await this.deps.fetch(url, {
        ...init,
        method,
        cache: "no-store",
        redirect: "error",
        referrerPolicy: "no-referrer",
      });
    } catch (error) {
      throw new ApiFailure(0, "network", error instanceof Error ? error.message : null);
    }
  }
}

function parse(text: string): unknown {
  if (text === "") return undefined;
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}
