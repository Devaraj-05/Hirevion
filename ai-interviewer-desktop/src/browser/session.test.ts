import { describe, expect, it } from "vitest";
import { ApiClient, CSRF_COOKIE, csrfToken } from "./api";
import { newDeviceKey } from "./crypto";
import { BrowserSession } from "./session";

const ORIGIN = "https://candidate.test";
const PROFILE = {
  candidate: { id: "c", name: "Asha", email: "asha@example.test", locale: "en-IN" },
  organization: {
    id: "o",
    name: "Acme",
    support_email: null,
    brand: {
      name: "Acme",
      accent_color: "#000000",
      logo_url: "https://api.test/api/v1/branding/logos/abc",
    },
  },
  interviews: [],
};

interface Seen {
  method: string;
  path: string;
  init: RequestInit;
  headers: Headers;
}

/** The API as this page meets it: answers by path, and remembers every call. */
async function world(
  answers: Record<string, (seen: Seen, count: number) => Response | Promise<Response>>,
  over: { cookie?: string; skewMs?: number } = {},
) {
  const calls: Seen[] = [];
  const state = { cookie: over.cookie ?? "", now: 1_000_000 };
  const fetcher = (async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const { pathname } = new URL(String(input));
    const path = pathname.replace("/api/v1/", "");
    const seen = { method: init.method ?? "GET", path, init, headers: new Headers(init.headers) };
    if (path === "time") {
      const at = state.now + (over.skewMs ?? 0);
      return Response.json({ received_at_ms: at, sent_at_ms: at });
    }
    calls.push(seen);
    const count = calls.filter((one) => one.path === path).length;
    const answer = answers[path];
    if (!answer) throw new TypeError(`nothing answers ${path}`);
    return answer(seen, count);
  }) as typeof fetch;
  const api = new ApiClient({
    origin: ORIGIN,
    key: await newDeviceKey(),
    fetch: fetcher,
    now: () => state.now,
    cookies: () => state.cookie,
  });
  const session = new BrowserSession(api, { name: "Firefox 141", os: "Linux" }, ORIGIN);
  return { calls, state, api, session };
}

const problem = (status: number, code: string) =>
  Response.json({ code, detail: "why" }, { status });
const tokens = (name: string) => ({ access_token: name, token_type: "DPoP", expires_in: 600 });
const claims = (headers: Headers) =>
  JSON.parse(
    atob(
      (headers.get("DPoP") ?? "").split(".")[1]?.replaceAll("-", "+").replaceAll("_", "/") ?? "",
    ),
  ) as { iat: number; htu: string };

describe("signing in from a browser", () => {
  it("shows the profile and never a token", async () => {
    const { session, calls } = await world({
      "candidate-auth/browser/login": () =>
        Response.json({ status: "ok", ...tokens("secret"), ...PROFILE }),
    });
    const result = await session.signIn("asha@example.test", "pw");
    expect(JSON.stringify(result)).not.toContain("secret");
    expect(result).toMatchObject({ status: "ok", candidate: { name: "Asha" } });
    // The logo comes through this host: the page may load pictures from nowhere else.
    expect(result).toMatchObject({ organization: { logo_data: "/api/v1/branding/logos/abc" } });
    expect(JSON.parse(String(calls[0]?.init.body))).toEqual({
      email: "asha@example.test",
      password: "pw",
      browser: { name: "Firefox 141", os: "Linux" },
    });
    expect(calls[0]?.init.credentials).toBe("same-origin");
  });

  it("asks for the emailed code on a new browser", async () => {
    const { session } = await world({
      "candidate-auth/browser/login": () =>
        Response.json({
          status: "otp_required",
          challenge_id: "ch",
          sent_to: "a***",
          expires_in: 1,
        }),
    });
    await expect(session.signIn("a", "b")).resolves.toEqual({
      status: "code_required",
      challenge_id: "ch",
      sent_to: "a***",
    });
  });

  it("restores a sign-in from the cookie, once for everybody who asks", async () => {
    const { session, calls } = await world(
      {
        "candidate-auth/browser/refresh": () => Response.json(tokens("t1")),
        "candidate-auth/me": () => Response.json(PROFILE),
      },
      { cookie: `other=1; ${CSRF_COOKIE}=double` },
    );
    await Promise.all([session.profile(), session.profile(), session.profile()]);
    const renewals = calls.filter((one) => one.path.endsWith("refresh"));
    expect(renewals).toHaveLength(1);
    expect(renewals[0]?.headers.get("X-CSRF-Token")).toBe("double");
    expect(renewals[0]?.init.keepalive).toBe(true);
    // Nothing in the call: the refresh token is in a cookie this code can't read.
    expect(renewals[0]?.init.body).toBeNull();
    // Every other call goes without cookies.
    const me = calls.find((one) => one.path === "candidate-auth/me");
    expect(me?.init.credentials).toBe("omit");
    expect(me?.headers.get("Authorization")).toBe("DPoP t1");
  });

  it("asks nobody when there is no sign-in to restore", async () => {
    const { session, calls } = await world({});
    await expect(session.profile()).rejects.toMatchObject({ code: "signed-out" });
    expect(calls).toHaveLength(0);
  });

  it("renews an access token that is about to end", async () => {
    const { session, calls, state } = await world(
      {
        "candidate-auth/browser/refresh": (_, count) => Response.json(tokens(`t${count}`)),
        "candidate-auth/me": () => Response.json(PROFILE),
      },
      { cookie: `${CSRF_COOKIE}=x` },
    );
    await session.profile();
    state.now += 575_000;
    await session.profile();
    expect(calls.filter((one) => one.path.endsWith("refresh"))).toHaveLength(2);
    expect(calls.at(-1)?.headers.get("Authorization")).toBe("DPoP t2");
  });
});

describe("the interview's own token", () => {
  it("is asked for once, and again when the server takes it back", async () => {
    const { session, calls } = await world(
      {
        "candidate-auth/browser/refresh": () => Response.json(tokens("access")),
        "candidate-auth/interviews/ab/session-token": (_, count) =>
          Response.json({ session_token: `s${count}` }),
        "interviews/ab/briefing": (seen) =>
          seen.headers.get("Authorization") === "DPoP s1"
            ? problem(401, "token-invalid")
            : Response.json({ ok: true }),
      },
      { cookie: `${CSRF_COOKIE}=x` },
    );
    await expect(session.forInterview("ab", "GET", "interviews/ab/briefing")).resolves.toEqual({
      ok: true,
    });
    await session.forInterview("ab", "GET", "interviews/ab/briefing");
    const asked = calls.filter((one) => one.path.endsWith("session-token"));
    expect(asked).toHaveLength(2);
  });

  it("is asked for again after a refusal, instead of keeping the refusal", async () => {
    const { session } = await world(
      {
        "candidate-auth/browser/refresh": () => Response.json(tokens("access")),
        "candidate-auth/interviews/ab/session-token": (_, count) =>
          count === 1 ? problem(503, "unavailable") : Response.json({ session_token: "s" }),
        "interviews/ab/session": () => Response.json({}),
      },
      { cookie: `${CSRF_COOKIE}=x` },
    );
    await expect(session.forInterview("ab", "GET", "interviews/ab/session")).rejects.toMatchObject({
      code: "unavailable",
    });
    await expect(session.forInterview("ab", "GET", "interviews/ab/session")).resolves.toEqual({});
  });
});

describe("the calls", () => {
  it("stamps proofs with the server's time on a computer whose clock is wrong", async () => {
    const { api, calls, state } = await world(
      { thing: () => Response.json({}) },
      { skewMs: 3_600_000 },
    );
    await api.send("GET", "thing");
    const proof = claims(calls[0]?.headers ?? new Headers());
    expect(proof.iat).toBe(Math.floor((state.now + 3_600_000) / 1000));
    expect(proof.htu).toBe(`${ORIGIN}/api/v1/thing`);
  });

  it("looks at the clock again once when a proof is refused", async () => {
    const { api, calls } = await world({
      thing: (_, count) => (count === 1 ? problem(401, "dpop-invalid") : Response.json({ ok: 1 })),
    });
    await expect(api.send("GET", "thing")).resolves.toEqual({ ok: 1 });
    expect(calls).toHaveLength(2);
  });

  it("says network when nothing answers, and keeps Retry-After", async () => {
    const { api } = await world({
      busy: () =>
        Response.json({ code: "rate-limited" }, { status: 429, headers: { "Retry-After": "7" } }),
    });
    await expect(api.send("GET", "nowhere")).rejects.toMatchObject({ status: 0, code: "network" });
    await expect(api.send("GET", "busy")).rejects.toMatchObject({
      code: "rate-limited",
      retryAfterMs: 7_000,
    });
  });

  it("finds its own cookie only", () => {
    expect(csrfToken(`a=1; ${CSRF_COOKIE}=v=w; b=2`)).toBe("v=w");
    expect(csrfToken(`x${CSRF_COOKIE}=1`)).toBeNull();
    expect(csrfToken("")).toBeNull();
  });
});
