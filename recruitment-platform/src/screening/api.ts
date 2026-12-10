import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Screening (PRD §15–18): ranking a job's resumes and reading the results. */

type Schemas = components["schemas"];
export type ScreeningSummary = Schemas["ScreeningSummary"];
export type RankedApplication = Schemas["RankedApplication"];
export type ApplicationScreening = Schemas["ApplicationScreening"];
export type ScreeningResult = Schemas["ScreeningResultResponse"];
/** A read resume of the job that isn't ranked yet: its application, to choose for ranking. */
export type UnrankedApplication = Schemas["ApplicationResponse"];

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const job = (id: string) => ({ path: { job_id: id } });

/** Ranks the resumes chosen (C8-33: nothing is ranked until someone chooses it); answers how
 * many it queued. */
export async function rankResumes(jobId: string, applicationIds: string[]): Promise<number> {
  const { data } = await apiClient().POST("/api/v1/jobs/{job_id}/screen", {
    params: job(jobId),
    body: { application_ids: applicationIds },
  });
  return required(data).queued;
}

/** The job's read resumes that aren't ranked yet, newest first, a page at a time. */
export async function listUnranked(
  jobId: string,
  query: { cursor?: string | null | undefined; limit?: number } = {},
): Promise<Page<UnrankedApplication>> {
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/applications", {
        params: {
          path: { job_id: jobId },
          query: {
            stage: "parsed",
            ...(query.limit ? { limit: query.limit } : {}),
            ...(query.cursor ? { cursor: query.cursor } : {}),
          },
        },
      })
    ).data,
  );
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
