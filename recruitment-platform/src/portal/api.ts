"use client";

import {
  type ApiClient,
  type components,
  createApiClient,
  isApiProblem,
  newIdempotencyKey,
} from "@hirevion/api-client";
import { readCookie } from "@/data/cookies";

/**
 * The portal's calls from the browser (ADR-0022). They go to `/api/v1/portal/*` on the portal's
 * own host, and repeat the candidate's CSRF cookie, never the recruiter's.
 */

export const PORTAL_CSRF_COOKIE = "__Host-hv_candidate_csrf";

export type RequestKind = components["schemas"]["PortalRequestCreate"]["kind"];
export type PortalRequestCreate = components["schemas"]["PortalRequestCreate"];

let client: ApiClient | undefined;

export function portalClient(): ApiClient {
  client ??= createApiClient({
    baseUrl: window.location.origin,
    csrfToken: () => readCookie(PORTAL_CSRF_COOKIE),
  });
  return client;
}

export type SignInResult =
  | { ok: true }
  | { ok: false; reason: "invalid" | "unavailable" }
  | { ok: false; reason: "locked"; retryAfter: number | null };

export async function portalSignIn(email: string, password: string): Promise<SignInResult> {
  try {
    await portalClient().POST("/api/v1/portal/auth/login", { body: { email, password } });
    return { ok: true };
  } catch (error) {
    if (isApiProblem(error) && error.status === 401) return { ok: false, reason: "invalid" };
    if (isApiProblem(error) && error.status === 429) {
      const retry = error.raw.retry_after;
      return { ok: false, reason: "locked", retryAfter: typeof retry === "number" ? retry : null };
    }
    return { ok: false, reason: "unavailable" };
  }
}

/** Ends the portal session. Failures are ignored: the browser signs out regardless. */
export async function portalSignOut(): Promise<void> {
  try {
    await portalClient().POST("/api/v1/portal/auth/logout");
  } catch {
    // Already signed out, or the API is unreachable.
  }
}

export async function portalForgotPassword(
  email: string,
): Promise<"sent" | "limited" | "unavailable"> {
  try {
    await portalClient().POST("/api/v1/portal/auth/password/forgot", { body: { email } });
    return "sent";
  } catch (error) {
    return isApiProblem(error) && error.status === 429 ? "limited" : "unavailable";
  }
}

/** What an emailed link still opens. `unknown`: it couldn't be asked, so try it. */
export type LinkState =
  | { state: "usable"; email: string; company: string }
  | { state: "gone" }
  | { state: "unknown" };

/** Asks about a link without using it up. */
export async function portalLink(mode: "set" | "reset", token: string): Promise<LinkState> {
  try {
    const { data } = await portalClient().POST("/api/v1/portal/auth/link", {
      body: { token, kind: mode === "set" ? "invitation" : "reset" },
    });
    if (!data) return { state: "unknown" };
    if (!data.usable) return { state: "gone" };
    return { state: "usable", email: data.email ?? "", company: data.organization ?? "" };
  } catch (error) {
    // An address that was cut short isn't a link at all.
    return { state: isApiProblem(error) && error.status === 422 ? "gone" : "unknown" };
  }
}

export type PasswordResult =
  | { ok: true }
  | { ok: false; reason: "expired" | "unavailable" }
  | { ok: false; reason: "rejected"; codes: string[] };

/** From an emailed link: the invitation's first password (`set`) or a reset. */
export async function portalSetPassword(
  mode: "set" | "reset",
  token: string,
  password: string,
): Promise<PasswordResult> {
  try {
    const path =
      mode === "set" ? "/api/v1/portal/auth/password/set" : "/api/v1/portal/auth/password/reset";
    await portalClient().POST(path, { body: { token, password } });
    return { ok: true };
  } catch (error) {
    if (isApiProblem(error) && error.code === "invalid-token") {
      return { ok: false, reason: "expired" };
    }
    if (isApiProblem(error) && error.code === "password-rejected") {
      return { ok: false, reason: "rejected", codes: error.errors.map((item) => item.detail) };
    }
    return { ok: false, reason: "unavailable" };
  }
}

export type ConsentRecord = components["schemas"]["ConsentRecord"];
export type WithdrawResult =
  | { ok: true; record: ConsentRecord }
  | { ok: false; reason: "running" | "limited" | "unavailable" };

/** Takes back what the candidate agreed to; the answer says what that did. */
export async function withdrawConsent(
  interviewId: string,
  purposes: string[],
): Promise<WithdrawResult> {
  try {
    const { data } = await portalClient().POST("/api/v1/portal/consent/{interview_id}/withdraw", {
      params: { path: { interview_id: interviewId } },
      body: { purposes },
    });
    return data ? { ok: true, record: data } : { ok: false, reason: "unavailable" };
  } catch (error) {
    if (isApiProblem(error) && error.code === "interview-running") {
      return { ok: false, reason: "running" };
    }
    if (isApiProblem(error) && error.status === 429) return { ok: false, reason: "limited" };
    return { ok: false, reason: "unavailable" };
  }
}

export type PortalTimes = components["schemas"]["PortalTimes"];
export type TimesResult =
  | { ok: true; times: PortalTimes }
  | { ok: false; reason: "taken" | "gone" | "late" | "limited" | "other" };

const TIME_PROBLEMS: Record<string, "taken" | "gone" | "late"> = {
  "time-taken": "taken",
  "time-gone": "gone",
  "time-passed": "late",
  "too-late-to-change": "late",
  "choosing-closed": "late",
  "no-times-offered": "late",
};

async function timesAnswer(call: Promise<{ data?: PortalTimes }>): Promise<TimesResult> {
  try {
    const { data } = await call;
    return data ? { ok: true, times: data } : { ok: false, reason: "other" };
  } catch (error) {
    if (!isApiProblem(error)) return { ok: false, reason: "other" };
    if (error.status === 429) return { ok: false, reason: "limited" };
    return { ok: false, reason: TIME_PROBLEMS[error.code] ?? "other" };
  }
}

const TIMES = "/api/v1/portal/interviews/{interview_id}/times";
const of = (interviewId: string) => ({ path: { interview_id: interviewId } });

/** The times as they are now: others choose from them too. */
export function readTimes(interviewId: string): Promise<TimesResult> {
  return timesAnswer(portalClient().GET(TIMES, { params: of(interviewId) }));
}

/** Takes a time, or moves to it. `timezone` is where the candidate is, for their emails. */
export function chooseTime(
  interviewId: string,
  timeId: string,
  timezone: string,
): Promise<TimesResult> {
  return timesAnswer(
    portalClient().POST(TIMES, {
      params: of(interviewId),
      body: { time_id: timeId, timezone },
    }),
  );
}

export function giveUpTime(interviewId: string): Promise<TimesResult> {
  return timesAnswer(portalClient().DELETE(TIMES, { params: of(interviewId) }));
}

export function noTimeSuits(interviewId: string, note: string): Promise<TimesResult> {
  return timesAnswer(
    portalClient().POST(`${TIMES}/none`, { params: of(interviewId), body: { note } }),
  );
}

export type RequestResult =
  | { ok: true; reference: string }
  | { ok: false; reason: "invalid"; problem: string }
  | { ok: false; reason: "limited" | "unavailable" };

export async function createPortalRequest(body: PortalRequestCreate): Promise<RequestResult> {
  try {
    const { data } = await portalClient().POST("/api/v1/portal/requests", {
      body,
      headers: { "Idempotency-Key": newIdempotencyKey() },
    });
    return { ok: true, reference: data?.reference ?? "" };
  } catch (error) {
    if (isApiProblem(error) && error.status === 429) return { ok: false, reason: "limited" };
    if (isApiProblem(error) && error.status >= 400 && error.status < 500) {
      return { ok: false, reason: "invalid", problem: error.title };
    }
    return { ok: false, reason: "unavailable" };
  }
}

/** Stops the company's recruiters' emails, or takes that back, with the link's own signed token:
 * what they get now, or null when it couldn't be changed. */
export async function changeEmailPreference(
  token: string,
  action: "stop" | "resume",
): Promise<components["schemas"]["Preference"] | null> {
  const link = { params: { path: { token } } };
  try {
    const { data } =
      action === "stop"
        ? await portalClient().POST("/api/v1/mail/preferences/{token}/stop", link)
        : await portalClient().POST("/api/v1/mail/preferences/{token}/resume", link);
    return data ?? null;
  } catch {
    return null;
  }
}
