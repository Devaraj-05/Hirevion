import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Screening (PRD §15–18): ranking a job's resumes and reading the results. */

type Schemas = components["schemas"];
export type ScreeningSummary = Schemas["ScreeningSummary"];
export type RankedApplication = Schemas["RankedApplication"];
export type ApplicationScreening = Schemas["ApplicationScreening"];
export type ScreeningResult = Schemas["ScreeningResultResponse"];

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const job = (id: string) => ({ path: { job_id: id } });

/** Ranks `count` of the job's read resumes not ranked yet, oldest first; answers how many it
 * queued (C8-25: "Rank N of M"). */
export async function rankResumes(jobId: string, count: number): Promise<number> {
  const { data } = await apiClient().POST("/api/v1/jobs/{job_id}/screen", {
    params: job(jobId),
    body: { count },
  });
  return required(data).queued;
}

export async function getScreeningSummary(jobId: string): Promise<ScreeningSummary> {
  return required(
    (await apiClient().GET("/api/v1/jobs/{job_id}/screening-summary", { params: job(jobId) })).data,
  );
}

export async function listScreeningResults(
  jobId: string,
  query: { stage?: string | undefined; cursor?: string | null | undefined; limit?: number } = {},
): Promise<Page<RankedApplication>> {
  const clean = Object.fromEntries(
    Object.entries(query).filter(
      ([, value]) => value !== undefined && value !== null && value !== "",
    ),
  );
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/screening-results", {
        params: { path: { job_id: jobId }, query: clean },
      })
    ).data,
  );
}

export async function getApplicationScreening(
  applicationId: string,
): Promise<ApplicationScreening> {
  return required(
    (
      await apiClient().GET("/api/v1/applications/{application_id}/screening", {
        params: { path: { application_id: applicationId } },
      })
    ).data,
  );
}
