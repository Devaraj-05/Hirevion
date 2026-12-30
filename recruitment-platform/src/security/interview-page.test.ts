// @vitest-environment node
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { proxy } from "../proxy";
import { interviewCsp } from "./interview-csp";
import { isInterviewPage } from "./interview-page";

const ask = (path: string, host: string) =>
  proxy(new NextRequest(`http://localhost:3000${path}`, { headers: { host } }));
const CANDIDATE = "candidate.hirevion.localhost";

function directive(csp: string, name: string): string {
  return csp.split("; ").find((part) => part.startsWith(`${name} `)) ?? "";
}

describe("the interview's page", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("is served on the candidates' host, with what an interview needs and no more", async () => {
    vi.stubEnv("HV_STORAGE_PUBLIC_ORIGIN", "https://acct.blob.core.windows.net");
    vi.stubEnv("HV_LIVEKIT_PUBLIC_URL", "wss://livekit.example.test");
    const page = await ask("/interview", CANDIDATE);
    expect(page.headers.get("x-middleware-rewrite")).toBe(
      "http://localhost:3000/interview/index.html",
    );
    const csp = page.headers.get("content-security-policy") ?? "";
    expect(directive(csp, "default-src")).toBe("default-src 'none'");
    expect(directive(csp, "script-src")).toBe("script-src 'self' 'wasm-unsafe-eval'");
    expect(directive(csp, "connect-src")).toBe(
      "connect-src 'self' https://acct.blob.core.windows.net wss://livekit.example.test https://livekit.example.test",
    );
    const allowed = page.headers.get("permissions-policy") ?? "";
    for (const feature of ["camera", "microphone", "display-capture", "screen-wake-lock"]) {
      expect(allowed).toContain(`${feature}=(self)`);
    }
    expect(allowed).toContain("geolocation=()");
  });

  it("gives its files the same headers and leaves their paths alone", async () => {
    const file = await ask("/interview/assets/main.js", CANDIDATE);
    expect(file.headers.get("x-middleware-next")).toBe("1");
    expect(file.headers.get("content-security-policy")).toContain("default-src 'none'");
  });

  it("isn't on the recruiters' host, and changes nothing for the portal", async () => {
    const recruiter = await ask("/interview", "app.hirevion.localhost");
    expect(recruiter.headers.get("x-middleware-rewrite")).not.toContain("index.html");
    expect(recruiter.headers.get("permissions-policy")).toContain("camera=()");
    const portal = await ask("/interviews", CANDIDATE);
    expect(portal.headers.get("x-middleware-rewrite")).toBe(
      "http://localhost:3000/portal/interviews",
    );
    expect(portal.headers.get("permissions-policy")).toContain("camera=()");
    expect(isInterviewPage("/interviewer")).toBe(false);
  });

  it("takes no address that would open the policy", () => {
    for (const bad of [
      "*",
      "https://*.example.test",
      "javascript:alert(1)",
      "https://a.test; script-src *",
    ]) {
      expect(directive(interviewCsp({ storage: bad, livekit: bad }), "connect-src")).toBe(
        "connect-src 'self'",
      );
    }
  });
});
