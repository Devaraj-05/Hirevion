import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Reports (SP-17; PRD §68, §69, §99): a report is a document of blocks the web renders and the
 * server renders to a PDF. The web reads the coding report on the Evaluation page's Code tab
 * (C8-27); the other reports, the exports and the candidate's release keep their APIs. Failures
 * are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type ReportDocument = Schemas["ReportDocument"];
export type ReportSection = Schemas["ReportSection"];
export type ReportBlock = ReportSection["blocks"][number];

export async function getCodingReport(id: string): Promise<ReportDocument> {
  const { data } = await apiClient().GET("/api/v1/interviews/{interview_id}/reports/coding", {
    params: { path: { interview_id: id } },
  });
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export const reportKeys = {
  coding: (id: string) => ["reports", "coding", id] as const,
};
