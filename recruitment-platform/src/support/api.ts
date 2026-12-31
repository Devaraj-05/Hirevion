import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Support tools (ADR-0174): an interview's technical history, and the problems its candidate
 * reported from the interview app. */

type Schemas = components["schemas"];
export type Diagnostics = Schemas["DiagnosticsResponse"];
export type TechnicalEntry = Schemas["TechnicalEntry"];
export type ProblemReport = Schemas["ProblemReportView"];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getDiagnostics(interviewId: string): Promise<Diagnostics> {
  return required(
    (
      await apiClient().GET("/api/v1/interviews/{interview_id}/diagnostics", {
        params: { path: { interview_id: interviewId } },
      })
    ).data,
  );
}

/** The same without the candidate's name or words, for Hirevion's support. */
export async function getDiagnosticsFile(interviewId: string): Promise<Blob> {
  return required(
    (
      await apiClient().GET("/api/v1/interviews/{interview_id}/diagnostics/file", {
        params: { path: { interview_id: interviewId } },
        parseAs: "blob",
      })
    ).data as Blob | undefined,
  );
}

/** The app's log as the candidate saw it. Opening it is on record. */
export async function getProblemLog(reportId: string): Promise<string> {
  return required(
    (
      await apiClient().GET("/api/v1/problem-reports/{report_id}/log", {
        params: { path: { report_id: reportId } },
      })
    ).data,
  ).log;
}

export async function closeProblemReport(reportId: string): Promise<ProblemReport> {
  return required(
    (
      await apiClient().POST("/api/v1/problem-reports/{report_id}/close", {
        params: { path: { report_id: reportId } },
      })
    ).data,
  );
}

export const supportKeys = {
  diagnostics: (interviewId: string) => ["support", "diagnostics", interviewId] as const,
};
