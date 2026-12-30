import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The organisation's side of the careers pages (ADR-0151). */

export type CareersSettings = components["schemas"]["CareersSettings"];
export type CareersSettingsBody = components["schemas"]["CareersSettingsBody"];
export type JobPosting = components["schemas"]["JobPostingResponse"];
export type JobPostingBody = components["schemas"]["JobPostingBody"];
export type CareersQuestion = components["schemas"]["CareersQuestion"];
export type SentForm = components["schemas"]["SentFormResponse"];

export const careersKeys = {
  settings: ["organization", "careers"] as const,
  posting: (jobId: string) => ["jobs", "detail", jobId, "posting"] as const,
  sentForms: (applicationId: string) => ["applications", applicationId, "sent-forms"] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getCareersSettings(): Promise<CareersSettings> {
  return required((await apiClient().GET("/api/v1/organization/careers")).data);
}

export async function saveCareersSettings(body: CareersSettingsBody): Promise<CareersSettings> {
  return required((await apiClient().PUT("/api/v1/organization/careers", { body })).data);
}

export async function getPosting(jobId: string): Promise<JobPosting> {
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/posting", {
        params: { path: { job_id: jobId } },
      })
    ).data,
  );
}

export async function savePosting(jobId: string, body: JobPostingBody): Promise<JobPosting> {
  return required(
    (
      await apiClient().PUT("/api/v1/jobs/{job_id}/posting", {
        params: { path: { job_id: jobId } },
        body,
      })
    ).data,
  );
}

export async function getSentForms(applicationId: string): Promise<SentForm[]> {
  return required(
    (
      await apiClient().GET("/api/v1/applications/{application_id}/sent-forms", {
        params: { path: { application_id: applicationId } },
      })
    ).data,
  );
}
