import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Reports (SP-17; PRD §68, §69, §99): a report is a document of blocks the web renders and the
 * server renders to a PDF. The web reads the coding report on the Evaluation page's Code tab
 * (C8-27), and shows and releases what the candidate may read of their interview (Q83). The
 * other reports and the exports keep their APIs. Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type ReportDocument = Schemas["ReportDocument"];
export type ReportSection = Schemas["ReportSection"];
export type ReportBlock = ReportSection["blocks"][number];
export type CandidateReport = Schemas["CandidateReportResponse"];
export type CandidateReportItem = Schemas["CandidateReportItem"];
export type FeedbackWarning = NonNullable<CandidateReportItem["warnings"]>[number];
export type FeedbackDrafts = Record<string, { text: string; include: boolean }>;

/** The five parts a recruiter may share with a candidate, in the order they're read. */
export const FEEDBACK_ITEMS = [
  "completion",
  "general_feedback",
  "technical_feedback",
  "coding_feedback",
  "next_step",
] as const;
export type FeedbackItem = (typeof FEEDBACK_ITEMS)[number];
/** The longest text of one part (the API's rule). */
export const FEEDBACK_LENGTH = 4000;

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const one = (id: string) => ({ path: { interview_id: id } });

export async function getCodingReport(id: string): Promise<ReportDocument> {
  return required(
    (
      await apiClient().GET("/api/v1/interviews/{interview_id}/reports/coding", {
        params: one(id),
      })
    ).data,
  );
}

export async function getCandidateReport(id: string): Promise<CandidateReport> {
  return required(
    (
      await apiClient().GET("/api/v1/interviews/{interview_id}/candidate-report", {
        params: one(id),
      })
    ).data,
  );
}

export async function saveCandidateReport(
  id: string,
  items: FeedbackDrafts,
): Promise<CandidateReport> {
  return required(
    (
      await apiClient().PUT("/api/v1/interviews/{interview_id}/candidate-report", {
        params: one(id),
        body: { items },
      })
    ).data,
  );
}

/** Shares the saved text with the candidate, as it reads now. */
export async function approveCandidateReport(id: string): Promise<CandidateReport> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/candidate-report/approve", {
        params: one(id),
      })
    ).data,
  );
}

export async function withdrawCandidateReport(
  id: string,
  reason: string,
): Promise<CandidateReport> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/candidate-report/withdraw", {
        params: one(id),
        body: { reason },
      })
    ).data,
  );
}

/** Which parts the organisation lets recruiters share. */
export async function getFeedbackSettings(): Promise<Record<string, boolean>> {
  return required((await apiClient().GET("/api/v1/organization/candidate-report")).data).items;
}

export async function saveFeedbackSettings(
  items: Record<string, boolean>,
): Promise<Record<string, boolean>> {
  return required(
    (await apiClient().PUT("/api/v1/organization/candidate-report", { body: { items } })).data,
  ).items;
}

export const reportKeys = {
  coding: (id: string) => ["reports", "coding", id] as const,
  candidate: (id: string) => ["reports", "candidate", id] as const,
  feedbackSettings: ["organization", "candidate-report"] as const,
};
