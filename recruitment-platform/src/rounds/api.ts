import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** A job's own rounds (ADR-0124): their order, who is where, moving people, notes. */

type Schemas = components["schemas"];
export type JobRounds = Schemas["JobRounds"];
export type RoundItem = Schemas["RoundItem"];
export type RoundBody = Schemas["RoundBody"];
export type RoundKind = RoundItem["kind"];
export type DefaultRound = Schemas["DefaultRound"];
export type MoveResult = Schemas["MoveResponse"];
export type ApplicationRounds = Schemas["ApplicationRounds"];
export type RoundNoteBody = Schemas["HiringInputBody"];
export type Recommendation = RoundNoteBody["recommendation"];

export const ROUND_KINDS = [
  "ai_interview",
  "live_interview",
  "assessment",
  "hr",
  "other",
] as const satisfies readonly RoundKind[];
export const RECOMMENDATIONS = [
  "strong_hire",
  "hire",
  "hold",
  "no_hire",
  "strong_no_hire",
] as const satisfies readonly Recommendation[];
export const MAX_ROUNDS = 12;

export const keys = {
  job: (jobId: string) => ["jobs", "detail", jobId, "rounds"] as const,
  application: (id: string) => ["applications", id, "rounds"] as const,
  defaults: ["organization", "rounds"] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getJobRounds(jobId: string): Promise<JobRounds> {
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/rounds", {
        params: { path: { job_id: jobId } },
      })
    ).data,
  );
}

export async function saveJobRounds(jobId: string, rounds: RoundBody[]): Promise<JobRounds> {
  return required(
    (
      await apiClient().PUT("/api/v1/jobs/{job_id}/rounds", {
        params: { path: { job_id: jobId } },
        body: { rounds },
      })
    ).data,
  );
}

/** The rounds a new job is offered; none until the organisation chooses its own. */
export async function getDefaultRounds(): Promise<DefaultRound[]> {
  return required((await apiClient().GET("/api/v1/hiring-rounds/defaults")).data).rounds;
}

export async function saveDefaultRounds(rounds: DefaultRound[]): Promise<DefaultRound[]> {
  return required(
    (await apiClient().PUT("/api/v1/hiring-rounds/defaults", { body: { rounds } })).data,
  ).rounds;
}

export async function moveToRound(
  jobId: string,
  body: { application_ids: string[]; round_id: string; reason?: string; preview?: boolean },
): Promise<MoveResult> {
  return required(
    (
      await apiClient().POST("/api/v1/jobs/{job_id}/rounds/moves", {
        params: { path: { job_id: jobId } },
        body: { preview: false, ...body },
      })
    ).data,
  );
}

export async function getApplicationRounds(applicationId: string): Promise<ApplicationRounds> {
  return required(
    (
      await apiClient().GET("/api/v1/applications/{application_id}/rounds", {
        params: { path: { application_id: applicationId } },
      })
    ).data,
  );
}

export async function addRoundNote(
  applicationId: string,
  body: RoundNoteBody,
): Promise<ApplicationRounds> {
  return required(
    (
      await apiClient().POST("/api/v1/applications/{application_id}/rounds/notes", {
        params: { path: { application_id: applicationId } },
        body,
      })
    ).data,
  );
}
