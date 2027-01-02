import { createHash, createPublicKey, randomUUID, verify } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { interviewCsp } from "../../../recruitment-platform/src/security/interview-csp";
import { ANSWERS, profile } from "../pages/native";

/**
 * The server's side for an interview in a browser (ADR-0164), with the real API's rules where the
 * page depends on them: the refresh token only in a cookie and good once, a DPoP proof on every
 * call checked against the sign-in's key, one attempt with one computer, segments that are there
 * once their bytes match, and the storage on an origin of its own with the CORS rule that
 * `hv storage-init` sets. The page is the built one, under the CSP the web app gives it.
 */

const SITE = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../../recruitment-platform/public/interview",
);
const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".mjs": "text/javascript",
  ".css": "text/css",
  ".wasm": "application/wasm",
  ".woff2": "font/woff2",
  ".json": "application/json",
  ".svg": "image/svg+xml",
};
const API = "/api/v1/";
const REFRESH = "__Host-hv_interview_refresh";
const CSRF = "__Host-hv_interview_csrf";
/** `hirevion_core/storage/service.py`. */
const STORAGE_HEADERS = new Set([
  "content-type",
  "x-ms-blob-content-type",
  "x-ms-blob-type",
  "x-ms-version",
  "x-ms-date",
  "x-ms-client-request-id",
]);
const BRIEFING = (
  ANSWERS["interview_request:briefing"] as {
    ok: { notice: { items: { purpose: string }[] } };
  }
).ok;
export const INTERVIEW = "018f2c1e-0000-7000-8000-00000000c132";
export const EMAIL = "meera@example.test";

export interface Segment {
  id: string;
  track: string;
  seq: number;
  started_at: string;
  duration_ms: number;
  bytes: number;
  sha256: string;
  container: string;
  codec: string;
  acknowledged: boolean;
}

interface Call {
  method: string;
  path: string;
  body: Record<string, unknown>;
  key: string;
}

class Problem extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly extra: Record<string, unknown> = {},
  ) {
    super(code);
  }
}

const sha256 = (data: Buffer | string) => createHash("sha256").update(data);

async function bodyOf(request: IncomingMessage): Promise<Buffer> {
  const parts: Buffer[] = [];
  for await (const part of request) parts.push(part as Buffer);
  return Buffer.concat(parts);
}

function cookiesOf(request: IncomingMessage): Map<string, string> {
  return new Map(
    (request.headers.cookie ?? "")
      .split(";")
      .map((one) => one.trim().split("=") as [string, string]),
  );
}

export class InterviewService {
  /** Every call that arrived, as `POST start`, with the seconds since the interview's start. */
  readonly calls: string[] = [];
  readonly segments = new Map<string, Segment>();
  readonly files = new Map<string, Buffer>();
  readonly events: Record<string, unknown>[] = [];
  readonly beats: Record<string, unknown>[] = [];
  /** The keys that signed in: a reload must come back with the same one. */
  readonly keys = new Set<string>();
  readonly problems: string[] = [];
  consents: Record<string, unknown> | null = null;
  /** The technical problem the candidate reported, as it arrived. */
  reported: Record<string, unknown> | null = null;
  checks: { results: { check: string; status: string; value?: string | null }[] } | null = null;
  status: "invited" | "in_progress" | "completed" = "invited";
  starts = 0;
  page = "";
  private storage = "";
  private refresh: { value: string; csrf: string; key: string } | null = null;
  private readonly tokens = new Map<string, { key: string; scope: "candidate" | "interview" }>();
  private readonly proofs = new Set<string>();
  private readonly blocks = new Map<string, Map<string, Buffer>>();
  private readonly servers: Server[] = [];
  private startedBy: string | null = null;
  startedAt = 0;

  async open(): Promise<void> {
    this.storage = await this.listen((request, response) => this.store(request, response));
    this.page = await this.listen((request, response) => this.answer(request, response));
  }

  async close(): Promise<void> {
    for (const server of this.servers) {
      server.closeAllConnections();
      await new Promise((resolve) => server.close(resolve));
    }
  }

  /** What the server holds of a track, in order; only what was acknowledged. */
  track(name: string): Segment[] {
    return [...this.segments.values()]
      .filter((one) => one.track === name && one.acknowledged)
      .sort((a, b) => a.seq - b.seq);
  }

  private async listen(
    handle: (request: IncomingMessage, response: ServerResponse) => Promise<void>,
  ): Promise<string> {
    const server = createServer((request, response) => {
      handle(request, response).catch((error) => {
        this.problems.push(`${request.method} ${request.url}: ${error}`);
        response.writeHead(500).end();
      });
    });
    this.servers.push(server);
    await new Promise<void>((resolve) => server.listen(0, "localhost", resolve));
    return `http://localhost:${(server.address() as AddressInfo).port}`;
  }

  // The page and the API

  private async answer(request: IncomingMessage, response: ServerResponse): Promise<void> {
    const { pathname } = new URL(request.url ?? "/", this.page);
    if (pathname.startsWith(API)) return this.api(request, response, pathname.slice(API.length));
    if (!pathname.startsWith("/interview/")) {
      response.writeHead(404).end();
      return;
    }
    const name = decodeURIComponent(pathname.slice("/interview/".length)) || "index.html";
    const file = path.join(SITE, name);
    const bytes = file.startsWith(SITE) ? await readFile(file).catch(() => null) : null;
    if (!bytes) {
      response.writeHead(404).end();
      return;
    }
    response
      .writeHead(200, {
        "Content-Type": TYPES[path.extname(file)] ?? "application/octet-stream",
        "Content-Security-Policy": interviewCsp({ storage: this.storage, livekit: undefined }),
        "Cache-Control": "no-store",
      })
      .end(bytes);
  }

  private async api(
    request: IncomingMessage,
    response: ServerResponse,
    route: string,
  ): Promise<void> {
    const raw = await bodyOf(request);
    const json = (request.headers["content-type"] ?? "").includes("json") && raw.length > 0;
    const method = request.method ?? "GET";
    const after = this.startedAt ? `${((Date.now() - this.startedAt) / 1000).toFixed(1)}s ` : "";
    this.calls.push(`${after}${method} ${route.replace(INTERVIEW, "{id}")}`);
    try {
      if (route === "time") {
        send(response, 200, { received_at_ms: Date.now(), sent_at_ms: Date.now() });
        return;
      }
      const call: Call = {
        method,
        path: route,
        body: json ? (JSON.parse(raw.toString()) as Record<string, unknown>) : {},
        key: this.prove(request, method, `${this.page}${API}${route}`),
      };
      const browser = /^candidate-auth\/browser\/(.+)$/.exec(route)?.[1];
      if (browser) this.signIn(request, response, browser, call);
      else send(response, 200, this.route(request, call));
    } catch (error) {
      if (!(error instanceof Problem)) throw error;
      const { status, code, extra } = error;
      send(response, status, { type: "about:blank", title: code, status, code, ...extra });
    }
  }

  /** RFC 9449: the key's own signature over this call, used once, and over the token it carries. */
  private prove(request: IncomingMessage, method: string, url: string): string {
    const [head, claims, signature] = String(request.headers.dpop ?? "").split(".");
    if (!head || !claims || !signature) throw new Problem(401, "dpop-invalid");
    const { typ, alg, jwk } = JSON.parse(Buffer.from(head, "base64url").toString());
    const said = JSON.parse(Buffer.from(claims, "base64url").toString());
    const signed = verify(
      "sha256",
      Buffer.from(`${head}.${claims}`),
      { key: createPublicKey({ key: jwk, format: "jwk" }), dsaEncoding: "ieee-p1363" },
      Buffer.from(signature, "base64url"),
    );
    const token = /^DPoP (.+)$/.exec(request.headers.authorization ?? "")?.[1];
    const ok =
      signed &&
      typ === "dpop+jwt" &&
      alg === "ES256" &&
      jwk.d === undefined &&
      said.htm === method &&
      said.htu === url &&
      Math.abs(said.iat * 1000 - Date.now()) < 60_000 &&
      !this.proofs.has(said.jti) &&
      (!token || said.ath === sha256(token).digest("base64url"));
    if (!ok) throw new Problem(401, "dpop-invalid");
    this.proofs.add(said.jti);
    const { crv, kty, x, y } = jwk;
    return sha256(JSON.stringify({ crv, kty, x, y })).digest("base64url");
  }

  private signIn(
    request: IncomingMessage,
    response: ServerResponse,
    action: string,
    call: Call,
  ): void {
    const cookies = cookiesOf(request);
    const held = cookies.get(REFRESH);
    if (request.headers.origin !== this.page) throw new Problem(403, "csrf-failed");
    if (held && request.headers["x-csrf-token"] !== cookies.get(CSRF)) {
      throw new Problem(403, "csrf-failed");
    }
    if (action === "login") {
      if (call.body.email !== EMAIL) throw new Problem(401, "invalid-credentials");
    } else if (action === "refresh") {
      if (!held || held !== this.refresh?.value) throw new Problem(401, "refresh-invalid");
      if (this.refresh.key !== call.key) throw new Problem(401, "dpop-invalid");
    } else if (action === "logout") {
      this.refresh = null;
      const gone = [REFRESH, CSRF].map((name) => `${name}=; Path=/; Secure; Max-Age=0`);
      response.writeHead(204, { "Set-Cookie": gone }).end();
      return;
    } else {
      throw new Problem(404, "not-found");
    }
    this.keys.add(call.key);
    this.refresh = { value: `rt_${randomUUID()}`, csrf: randomUUID(), key: call.key };
    const rest = "Path=/; Secure; SameSite=Strict; Max-Age=28800";
    send(
      response,
      200,
      {
        status: "ok",
        access_token: this.token(call.key, "candidate"),
        token_type: "DPoP",
        expires_in: 600,
        ...(action === "login" ? this.profile() : {}),
      },
      {
        "Set-Cookie": [
          `${REFRESH}=${this.refresh.value}; HttpOnly; ${rest}`,
          `${CSRF}=${this.refresh.csrf}; ${rest}`,
        ],
      },
    );
  }

  private token(key: string, scope: "candidate" | "interview"): string {
    const token = `${scope}.${randomUUID()}`;
    this.tokens.set(token, { key, scope });
    return token;
  }

  private profile() {
    if (this.status === "completed") return profile([]);
    const running = this.status === "in_progress";
    return profile([
      {
        id: INTERVIEW,
        status: this.status,
        third_eye: "off",
        coding: false,
        attempt: running ? "reconnect" : "available",
      },
    ]);
  }

  private route(request: IncomingMessage, call: Call): unknown {
    const token = /^DPoP (.+)$/.exec(request.headers.authorization ?? "")?.[1] ?? "";
    const session = this.tokens.get(token);
    if (!session || session.key !== call.key) throw new Problem(401, "token-invalid");
    // The tokens travel by themselves: a cookie here would be one the page sent by mistake.
    if (request.headers.cookie) this.problems.push(`${call.path} was sent with a cookie`);
    if (call.path === "candidate-auth/me") return this.profile();
    if (call.path === `candidate-auth/interviews/${INTERVIEW}/session-token`) {
      return {
        session_token: this.token(call.key, "interview"),
        token_type: "DPoP",
        expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        interview: {},
      };
    }
    if (session.scope !== "interview") throw new Problem(401, "token-invalid");
    const own = call.path.replace(`interviews/${INTERVIEW}/`, "");
    if (own.startsWith("recordings/") || own.startsWith("segments")) return this.recording(call);
    if (own.startsWith("proctoring/")) return this.monitoring(call);
    return this.interview(own, call);
  }

  private interview(action: string, call: Call): unknown {
    switch (action) {
      case "briefing":
        return {
          ...BRIEFING,
          // Without a phone, the notice has nothing about one either.
          notice: {
            ...BRIEFING.notice,
            items: BRIEFING.notice.items.filter((item) => item.purpose !== "third_eye"),
          },
          mandatory_checks: ["camera", "microphone", "speaker", "screen_capture", "network"],
          third_eye: "off",
          app_rules: null,
          // The eye check needs a real face; an approved adjustment takes it away.
          accommodations: { requested: [], approved: ["relaxed_gaze"] },
        };
      case "network-check/upload":
        return { ok: true };
      case "network-check/room":
        return { livekit_url: null, token: null, room: null };
      case "consents":
        this.consents = call.body;
        return { id: randomUUID(), complete: true, missing: [] };
      case "system-checks": {
        this.checks = call.body as unknown as InterviewService["checks"];
        const wanted = ["camera", "microphone", "speaker", "screen_capture", "network"];
        const passed = new Set(
          this.checks?.results.filter((one) => one.status === "pass").map((one) => one.check),
        );
        const failed = wanted.filter((one) => !passed.has(one));
        return { id: randomUUID(), passed: failed.length === 0, failed_mandatory: failed };
      }
      case "start":
        if (this.status === "completed") throw new Problem(409, "interview-already-taken");
        if (this.startedBy && this.startedBy !== call.key) {
          throw new Problem(409, "interview-other-device");
        }
        if (!this.startedBy && !(call.body.system_check_id && call.body.consent_id)) {
          throw new Problem(409, "checks-incomplete");
        }
        this.startedBy = call.key;
        this.startedAt ||= Date.now();
        this.status = "in_progress";
        this.starts += 1;
        // No room: the voice itself needs a media server, and is tested with one.
        return { livekit_url: null, room: `iv-${INTERVIEW}`, state: this.state() };
      case "session":
        return { state: this.state() };
      case "complete":
        this.status = "completed";
        return { state: this.state() };
      case "problem-reports":
        this.reported = call.body;
        return (ANSWERS["interview_request:problem_report"] as { ok: unknown }).ok;
      case "help":
        return (ANSWERS["interview_request:help"] as { ok: unknown }).ok;
      default:
        throw new Problem(404, "not-found");
    }
  }

  private state() {
    return {
      status: this.status,
      started_at: new Date(this.startedAt).toISOString(),
      deadline_at: new Date(this.startedAt + 2_700_000).toISOString(),
      remaining_seconds: 2_700,
      third_eye: "off",
      workspace: "none",
      question: {
        id: "q-1",
        index: 1,
        text: "Tell me about a service you kept running.",
        type: "experience",
        time_limit_seconds: null,
        workspace: "none",
        languages: [],
      },
      voice: "listening",
      stage: "experience",
      message: null,
      notice: null,
      records: ["screen", "camera", "mic"],
    };
  }

  private monitoring(call: Call): unknown {
    const queued = () => Math.max(0, ...this.events.map((one) => Number(one.seq)));
    if (call.path === "proctoring/session") {
      return {
        proctor_session_id: "proctor-1",
        policy_version: 1,
        level: "standard",
        checks: ["face", "focus"],
        thresholds: {},
        app_rules: { blocked: [], allowed: [] },
        single_display: false,
        heartbeat_seconds: 5,
        batch_max_events: 100,
        accommodations: ["relaxed_gaze"],
        acked_through: queued(),
      };
    }
    if (call.path === "proctoring/heartbeat") {
      this.beats.push(call.body);
      return { missing: [], snapshot_requests: [] };
    }
    if (call.path === "proctoring/events") {
      for (const event of call.body.events as Record<string, unknown>[]) {
        if (this.events.some((one) => one.seq === event.seq)) continue;
        if (Number(event.seq) !== queued() + 1) this.problems.push(`event ${event.seq} skipped`);
        this.events.push(event);
      }
      return { acked_through: queued(), missing: [] };
    }
    throw new Problem(404, "not-found");
  }

  private recording(call: Call): unknown {
    if (call.path === `recordings/interviews/${INTERVIEW}/segments`) {
      const tracks = ["screen-1", "camera", "mic"].map((name) => {
        const there = new Set(this.track(name).map((one) => one.seq));
        const through = there.size > 0 ? Math.max(...there) : null;
        const missing = [...Array(through ?? 0).keys()].filter((seq) => !there.has(seq));
        return [name, { acknowledged_through: through, missing }];
      });
      return { tracks: Object.fromEntries(tracks) };
    }
    if (call.path === "recordings/segments") {
      const asked = call.body as unknown as Segment;
      const known = [...this.segments.values()].find(
        (one) => one.track === asked.track && one.seq === asked.seq,
      );
      if (known?.acknowledged) {
        throw new Problem(409, "segment-acknowledged", { segment_id: known.id });
      }
      const id = known?.id ?? randomUUID();
      this.segments.set(id, { ...asked, id, acknowledged: false });
      return {
        segment_id: id,
        upload_url: `${this.storage}/recordings/${id}?sig=made-up`,
        expires_at: new Date(Date.now() + 900_000).toISOString(),
        headers: { "x-ms-blob-type": "BlockBlob", "Content-Type": `video/${asked.container}` },
      };
    }
    const id = /^recordings\/segments\/([0-9a-f-]+)\/ack$/.exec(call.path)?.[1] ?? "";
    const segment = this.segments.get(id);
    if (!segment) throw new Problem(404, "segment-not-found");
    const file = this.files.get(id);
    if (!file) throw new Problem(409, "blob-missing");
    const hash = sha256(file).digest("hex");
    if (hash !== segment.sha256 || hash !== call.body.sha256 || file.length !== segment.bytes) {
      throw new Problem(409, "hash-mismatch");
    }
    segment.acknowledged = true;
    return { status: "acknowledged" };
  }

  // The storage: Azure's Put Blob, Put Block and Put Block List behind its CORS rule

  private async store(request: IncomingMessage, response: ServerResponse): Promise<void> {
    const url = new URL(request.url ?? "/", this.storage);
    const id = url.pathname.split("/").at(-1) ?? "";
    if (request.headers.origin !== this.page) {
      response.writeHead(403).end();
      return;
    }
    const allow = { "Access-Control-Allow-Origin": this.page };
    if (request.method === "OPTIONS") {
      const asked = String(request.headers["access-control-request-headers"] ?? "")
        .split(",")
        .map((one) => one.trim().toLowerCase())
        .filter(Boolean);
      const refused = asked.filter((one) => !STORAGE_HEADERS.has(one));
      if (refused.length > 0) {
        this.problems.push(`the storage doesn't allow ${refused.join(", ")}`);
        response.writeHead(403).end();
        return;
      }
      response
        .writeHead(200, {
          ...allow,
          "Access-Control-Allow-Methods": "PUT",
          "Access-Control-Allow-Headers": asked.join(", "),
        })
        .end();
      return;
    }
    const body = await bodyOf(request);
    const kind = url.searchParams.get("comp");
    const blocks = this.blocks.get(id) ?? new Map<string, Buffer>();
    this.blocks.set(id, blocks);
    if (kind === "block") {
      blocks.set(url.searchParams.get("blockid") ?? "", body);
    } else if (kind === "blocklist") {
      const ids = [...body.toString().matchAll(/<Latest>([^<]+)<\/Latest>/g)].map((one) => one[1]);
      const parts = ids.map((one) => blocks.get(one ?? ""));
      if (parts.some((one) => !one)) {
        response.writeHead(400, allow).end();
        return;
      }
      this.files.set(id, Buffer.concat(parts as Buffer[]));
    } else {
      if (request.headers["x-ms-blob-type"] !== "BlockBlob") {
        response.writeHead(400, allow).end();
        return;
      }
      this.files.set(id, body);
    }
    response.writeHead(201, allow).end();
  }
}

function send(
  response: ServerResponse,
  status: number,
  body: unknown,
  headers: Record<string, string | string[]> = {},
): void {
  response
    .writeHead(status, {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
      ...headers,
    })
    .end(JSON.stringify(body));
}
