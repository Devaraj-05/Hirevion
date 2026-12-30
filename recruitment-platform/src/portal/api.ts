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

export type FutureJobs = components["schemas"]["FutureJobsResponse"];
export type FutureJobsResult =
  | { ok: true; state: FutureJobs }
  | { ok: false; reason: "changed" | "closed" | "limited" | "unavailable" };

function futureJobsProblem(error: unknown): FutureJobsResult {
  if (!isApiProblem(error)) return { ok: false, reason: "unavailable" };
  if (error.status === 429) return { ok: false, reason: "limited" };
  if (error.code === "notice-changed") return { ok: false, reason: "changed" };
  return {
    ok: false,
    reason: error.status === 409 || error.status === 404 ? "closed" : "unavailable",
  };
}

/** Agrees to being kept for future jobs, in the words of `notice`; null takes it back. */
export async function changeFutureJobs(notice: string | null): Promise<FutureJobsResult> {
  try {
    const { data } =
      notice === null
        ? await portalClient().DELETE("/api/v1/portal/future-jobs")
        : await portalClient().PUT("/api/v1/portal/future-jobs", {
            body: { notice_version: notice },
          });
    return data ? { ok: true, state: data } : { ok: false, reason: "unavailable" };
  } catch (error) {
    return futureJobsProblem(error);
  }
}

/** Answers a job the company asked them about: yes applies with the resume it has. */
export async function replyToInvitation(id: string, accept: boolean): Promise<FutureJobsResult> {
  try {
    const { data } = await portalClient().POST(
      "/api/v1/portal/future-jobs/invitations/{invitation_id}/reply",
      { params: { path: { invitation_id: id } }, body: { accept } },
    );
    return data ? { ok: true, state: data } : { ok: false, reason: "unavailable" };
  } catch (error) {
    return futureJobsProblem(error);
  }
}

export type ProtectedDetails = components["schemas"]["OwnProtectedDetails"];
type ProtectedAnswers = components["schemas"]["OwnProtectedDetailsUpdate"]["answers"];
/** The company changed what it asks, or how it explains it, since the page was opened. */
const CHANGED: readonly string[] = ["notice-changed", "not-asked", "unknown-answer"];

/** Keeps the candidate's own protected details (ADR-0143), in place of any from before. */
export async function saveProtectedDetails(
  answers: Record<string, string | null>,
  notice: string,
): Promise<
  | { ok: true; details: ProtectedDetails }
  | { ok: false; reason: "changed" | "limited" | "unavailable" }
> {
  try {
    const { data } = await portalClient().PUT("/api/v1/portal/protected-details", {
      body: { answers: answers as ProtectedAnswers, agreed: true, notice_version: notice },
    });
    return data ? { ok: true, details: data } : { ok: false, reason: "unavailable" };
  } catch (error) {
    if (isApiProblem(error) && error.status === 429) return { ok: false, reason: "limited" };
    if (isApiProblem(error) && CHANGED.includes(error.code)) {
      return { ok: false, reason: "changed" };
    }
    return { ok: false, reason: "unavailable" };
  }
}

export async function deleteProtectedDetails(): Promise<"ok" | "limited" | "unavailable"> {
  try {
    await portalClient().DELETE("/api/v1/portal/protected-details");
    return "ok";
  } catch (error) {
    return isApiProblem(error) && error.status === 429 ? "limited" : "unavailable";
  }
}

/** They have the news up to then in front of them. Nothing is said when it fails: it is new again
 * next time. */
export async function sawUpdates(until: string): Promise<void> {
  try {
    await portalClient().POST("/api/v1/portal/updates/seen", { body: { until } });
  } catch {
    // Not worth a word.
  }
}

export type TextAgreement = components["schemas"]["TextAgreement"];
export type TextChannel = TextAgreement["channel"];
export type TextProblem =
  | "number"
  | "notOffered"
  | "tooMany"
  | "wrong"
  | "expired"
  | "limited"
  | "unavailable";
export type TextResult =
  | { ok: true; channels: TextAgreement[] }
  | { ok: false; reason: TextProblem };

const TEXT_PROBLEMS: Record<string, TextProblem> = {
  "invalid-number": "number",
  "validation-failed": "number",
  "texts-not-offered": "notOffered",
  "too-many-codes": "tooMany",
  "wrong-code": "wrong",
  "code-expired": "expired",
};

async function textAnswer(call: Promise<{ data?: TextAgreement[] }>): Promise<TextResult> {
  try {
    const { data } = await call;
    return data ? { ok: true, channels: data } : { ok: false, reason: "unavailable" };
  } catch (error) {
    if (!isApiProblem(error)) return { ok: false, reason: "unavailable" };
    if (error.status === 429) return { ok: false, reason: "limited" };
    return { ok: false, reason: TEXT_PROBLEMS[error.code] ?? "unavailable" };
  }
}

/** The candidate agrees to texts to this number (ADR-0153); a code goes there first. */
export function agreeToTexts(channel: TextChannel, number: string): Promise<TextResult> {
  return textAnswer(
    portalClient().POST("/api/v1/portal/text-messages/{channel}", {
      params: { path: { channel } },
      body: { number, agreed: true },
    }),
  );
}

export function confirmTexts(channel: TextChannel, code: string): Promise<TextResult> {
  return textAnswer(
    portalClient().POST("/api/v1/portal/text-messages/{channel}/confirm", {
      params: { path: { channel } },
      body: { code },
    }),
  );
}

export function stopTexts(channel: TextChannel): Promise<TextResult> {
  return textAnswer(
    portalClient().DELETE("/api/v1/portal/text-messages/{channel}", {
      params: { path: { channel } },
    }),
  );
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
