import type { components } from "@hirevion/api-client";
import type { BadgeTone } from "@hirevion/ui";
import { apiClient } from "@/data/api";
import type { CursorPage } from "@/data/use-cursor-page";
import type { CodingLanguage } from "@/questions/api";

/** Interviews (PRD §24, §25): assignment, the list and detail, invitations and changes. */

type Schemas = components["schemas"];
type BookingOffer = Schemas["BookingOffer"];
export type Interview = Schemas["InterviewResponse"];
export type InterviewSummary = Schemas["InterviewSummary"];
/** What an interview can be held in (ADR-0161). */
export type InterviewLanguage = InterviewSummary["language"];
export const INTERVIEW_LANGUAGES = ["en", "hi"] as const satisfies readonly InterviewLanguage[];
export type InterviewStatus = Interview["status"];
export type InterviewEvent = Schemas["InterviewEventResponse"];
export type BulkResult = Schemas["BulkInterviewResult"];
export type DashboardSummary = Schemas["DashboardSummary"];
/** `completed` is every interview that is over, however it ended; `finished` only those held
 * (completed, evaluating, evaluated: C8-27's Evaluation page). */
export type StatusGroup = "upcoming" | "live" | "completed" | "finished" | "awaiting";

export const STATUS_TONES: Record<InterviewStatus, BadgeTone> = {
  scheduled: "neutral",
  invited: "info",
  in_progress: "accent",
  interrupted: "warning",
  completed: "success",
  evaluating: "accent",
  evaluated: "success",
  expired: "warning",
  cancelled: "neutral",
  abandoned: "danger",
};

/** What a recruiter may still do with an interview in each status. */
export function interviewActions(status: InterviewStatus) {
  return {
    invite: status === "scheduled" || status === "invited",
    reschedule: status === "scheduled" || status === "invited" || status === "expired",
    cancel: status === "scheduled" || status === "invited",
  };
}

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const one = (id: string) => ({ path: { interview_id: id } });

export async function listInterviews(
  query: {
    status_group?: StatusGroup | undefined;
    q?: string | undefined;
    job_id?: string | undefined;
    candidate_id?: string | undefined;
    limit?: number;
    cursor?: string | null | undefined;
  } = {},
): Promise<CursorPage<InterviewSummary>> {
  const cleaned = Object.fromEntries(
    Object.entries(query).filter(
      ([, value]) => value !== undefined && value !== null && value !== "",
    ),
  );
  return required(
    (
      await apiClient().GET("/api/v1/interviews", {
        params: { query: cleaned },
        // It is read again by itself, which doesn't count as somebody using the app.
        headers: { "X-Hirevion-Background": "1" },
      })
    ).data,
  );
}

export async function getInterview(id: string): Promise<Interview> {
  return required(
    (await apiClient().GET("/api/v1/interviews/{interview_id}", { params: one(id) })).data,
  );
}

export interface AssignInput {
  application_ids: string[];
  /** Absent: the job's template, else the organisation's standard one (C8-25). */
  template_id?: string | null;
  /** The window; or, instead of it, one of the two after it. */
  starts_at?: string;
  expires_at?: string;
  /** Times each candidate chooses from (ADR-0122). */
  booking?: BookingOffer | null;
  /** Times that are offered already. */
  booking_page_id?: string;
  /** The interview's length, 15 to 90 minutes (C8-25); absent: the template's. */
  duration_minutes?: number;
  reviewer_ids?: string[];
  /** The language it is held in, and whether the candidate may change it before the start;
   * absent: the template's (ADR-0161). */
  language?: InterviewLanguage;
  language_choice?: boolean;
  invite: boolean;
  /** The coding question as the recruiter set it (C8-11); null: the template's. */
  coding?: CodingChoice | null;
}

export interface CodingChoice {
  enabled: boolean;
  languages: CodingLanguage[];
  minutes: number;
  difficulty: "easy" | "medium" | "hard";
  /** How much of the overall score coding is, 0 to 50 percent; null: the organisation's. */
  weight: number | null;
  /** Whether the candidate may run their code on the question's examples (ADR-0141). */
  run_examples: boolean;
}

/** Assigns the same interview to every chosen application; the answer lists what it skipped. */
export async function assignInterviews(input: AssignInput): Promise<BulkResult> {
  return required((await apiClient().POST("/api/v1/interviews/bulk", { body: input })).data);
}

export async function sendInvitation(id: string): Promise<Interview> {
  return required(
    (await apiClient().POST("/api/v1/interviews/{interview_id}/invitation", { params: one(id) }))
      .data,
  );
}

export async function rescheduleInterview(
  id: string,
  body: { starts_at: string; expires_at: string; reason: string | null },
): Promise<Interview> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/reschedule", {
        params: one(id),
        body,
      })
    ).data,
  );
}

export async function cancelInterview(id: string, reason: string): Promise<Interview> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/cancel", {
        params: one(id),
        body: { reason },
      })
    ).data,
  );
}

export async function setInterviewReviewers(id: string, reviewerIds: string[]): Promise<Interview> {
  return required(
    (
      await apiClient().PUT("/api/v1/interviews/{interview_id}/reviewers", {
        params: one(id),
        body: { reviewer_ids: reviewerIds },
      })
    ).data,
  );
}

/** Holds an interview that hasn't started in another language (ADR-0161). */
export async function setInterviewLanguage(
  id: string,
  language: InterviewLanguage,
): Promise<Interview> {
  return required(
    (
      await apiClient().PUT("/api/v1/interviews/{interview_id}/language", {
        params: one(id),
        body: { language },
      })
    ).data,
  );
}

/** Whether an interview that hasn't started may be taken in a browser (ADR-0164). */
export async function setInterviewBrowser(id: string, allowed: boolean): Promise<Interview> {
  return required(
    (
      await apiClient().PUT("/api/v1/interviews/{interview_id}/browser", {
        params: one(id),
        body: { allowed },
      })
    ).data,
  );
}

export async function getDashboard(
  query: Record<string, string | undefined> = {},
): Promise<DashboardSummary> {
  const cleaned = Object.fromEntries(
    Object.entries(query).filter(([, value]) => value !== undefined && value !== ""),
  );
  return required(
    (await apiClient().GET("/api/v1/dashboard", { params: { query: cleaned } })).data,
  );
}

/** A `datetime-local` input's value as an ISO instant, in the browser's time zone. */
export function localToIso(value: string): string {
  return new Date(value).toISOString();
}

/** An instant as a `datetime-local` value, in the browser's time zone. */
export function isoToLocal(value: string | Date): string {
  const date = typeof value === "string" ? new Date(value) : value;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

export const interviewKeys = {
  list: ["interviews", "list"] as const,
  detail: (id: string) => ["interviews", "detail", id] as const,
  dashboard: ["dashboard"] as const,
};
