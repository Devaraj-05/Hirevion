import type { components } from "@hirevion/api-client";
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import { PATH_HEADER } from "@/auth/session";
import { portalLoginPath } from "./paths";

/**
 * The portal's server-side reads (ADR-0022). Pages fetch their data here, from the API, with the
 * candidate's own cookie only: the recruiter's cookie never leaves the browser for these calls.
 * A failed call is `null`, so a page shows "not available" instead of crashing.
 */

export const PORTAL_SESSION_COOKIE = "__Host-hv_candidate_session";

export type PortalSession = components["schemas"]["PortalSessionResponse"];
export type PortalInterviews = components["schemas"]["PortalInterviewList"];
export type PortalTimes = components["schemas"]["PortalTimes"];
export type PortalRequest = components["schemas"]["PortalRequestItem"];
export type PortalReports = components["schemas"]["PortalReportList"];
export type PortalApplications = components["schemas"]["PortalApplicationItem"][];
export type Notices = components["schemas"]["NoticesResponse"];
export type PolicyDocument = components["schemas"]["PolicyResponse"];
export type ConsentRecord = components["schemas"]["ConsentRecord"];
export type Downloads = components["schemas"]["DownloadsResponse"];
export type FutureJobs = components["schemas"]["FutureJobsResponse"];
export type ProtectedDetails = components["schemas"]["OwnProtectedDetails"];
export type EmailPreferenceState = components["schemas"]["Preference"];
export type TextAgreement = components["schemas"]["TextAgreement"];
export type PortalUpdate = components["schemas"]["PortalUpdate"];

const DEFAULT_API = "http://127.0.0.1:8000";
const TIMEOUT_MS = 3_000;

type Fetcher = typeof fetch;
type Env = Record<string, string | undefined>;

type Answer<T> = { ok: true; data: T } | { ok: false; missing: boolean };

/** GET `path` on the API as the candidate (or anonymously): the body, or null on any failure. */
export async function portalGet<T>(
  path: string,
  session: string | undefined,
  env: Env = process.env,
  fetcher: Fetcher = fetch,
): Promise<T | null> {
  const answer = await portalAnswer<T>(path, session, env, fetcher);
  return answer.ok ? answer.data : null;
}

/** The same, telling "there is no such thing" from "it couldn't be asked". */
export async function portalAnswer<T>(
  path: string,
  session: string | undefined,
  env: Env = process.env,
  fetcher: Fetcher = fetch,
): Promise<Answer<T>> {
  const requestHeaders: Record<string, string> = { accept: "application/json" };
  if (session) requestHeaders.cookie = `${PORTAL_SESSION_COOKIE}=${session}`;
  try {
    const response = await fetcher(`${env.HV_API_INTERNAL_URL ?? DEFAULT_API}/api/v1${path}`, {
      headers: requestHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!response.ok) return { ok: false, missing: [404, 422].includes(response.status) };
    return { ok: true, data: (await response.json()) as T };
  } catch {
    return { ok: false, missing: false };
  }
}

async function sessionCookie(): Promise<string | undefined> {
  return (await cookies()).get(PORTAL_SESSION_COOKIE)?.value;
}

/** The signed-in candidate, or null. */
export const getPortalSession = cache(async (): Promise<PortalSession | null> => {
  const token = await sessionCookie();
  return token ? portalGet<PortalSession>("/portal/auth/session", token) : null;
});

/** The signed-in candidate, or a redirect to sign in that comes back here. */
export async function requirePortalSession(): Promise<PortalSession> {
  const session = await getPortalSession();
  if (!session) redirect(portalLoginPath((await headers()).get(PATH_HEADER)));
  return session;
}

export async function getPortalInterviews(): Promise<PortalInterviews | null> {
  return portalGet<PortalInterviews>("/portal/interviews", await sessionCookie());
}

/** The times the candidate can choose from for one interview (ADR-0122). */
export async function getPortalTimes(id: string): Promise<PortalTimes | null> {
  return portalGet<PortalTimes>(
    `/portal/interviews/${encodeURIComponent(id)}/times`,
    await sessionCookie(),
  );
}

/** The reports a recruiter released to this candidate (PRD §99), and nothing else. */
export async function getPortalReports(): Promise<PortalReports | null> {
  return portalGet<PortalReports>("/portal/report", await sessionCookie());
}

/** The jobs the candidate applied for, and where each application is (ADR-0151). */
export async function getPortalApplications(): Promise<PortalApplications | null> {
  return portalGet<PortalApplications>("/portal/applications", await sessionCookie());
}

export async function getPortalRequests(): Promise<PortalRequest[] | null> {
  return portalGet<PortalRequest[]>("/portal/requests", await sessionCookie());
}

export async function getNotices(locale?: string): Promise<Notices | null> {
  const query = locale ? `?locale=${encodeURIComponent(locale)}` : "";
  return portalGet<Notices>(`/portal/notices${query}`, undefined);
}

/** One policy, as it is now or as an earlier `version` said it. */
export async function getPolicy(
  key: string,
  version: string | null,
  locale: string,
): Promise<Answer<PolicyDocument>> {
  const query = new URLSearchParams({ locale, ...(version ? { version } : {}) });
  return portalAnswer<PolicyDocument>(
    `/portal/policies/${encodeURIComponent(key)}?${query}`,
    undefined,
  );
}

/** What the candidate agreed to for each interview, as it stands (ADR-0128). */
export async function getPortalConsents(): Promise<ConsentRecord[] | null> {
  return portalGet<ConsentRecord[]>("/portal/consent", await sessionCookie());
}

/** Whether the candidate agreed to be kept for future jobs, and what they were asked (ADR-0144). */
export async function getPortalFutureJobs(): Promise<FutureJobs | null> {
  return portalGet<FutureJobs>("/portal/future-jobs", await sessionCookie());
}

/** The candidate's own protected details; null when the company doesn't ask (ADR-0143). */
export async function getPortalProtectedDetails(): Promise<ProtectedDetails | null> {
  return portalGet<ProtectedDetails>("/portal/protected-details", await sessionCookie());
}

/** What is new for the candidate (ADR-0152); empty when it can't be read. */
export async function getPortalUpdates(): Promise<PortalUpdate[]> {
  return (await portalGet<PortalUpdate[]>("/portal/updates", await sessionCookie())) ?? [];
}

/** The ways of getting texts the company offers; empty when it sends none (ADR-0153). */
export async function getPortalTexts(): Promise<TextAgreement[]> {
  return (await portalGet<TextAgreement[]>("/portal/text-messages", await sessionCookie())) ?? [];
}

export async function getDownloads(): Promise<Downloads | null> {
  return portalGet<Downloads>("/portal/downloads", undefined);
}
