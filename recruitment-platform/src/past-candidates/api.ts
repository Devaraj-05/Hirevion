import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Past candidates for a new job (audit Q102; ADR-0144): people who agreed to be kept for future
 * jobs. Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type PastMatches = Schemas["PastMatches"];
export type PastMatch = Schemas["PastMatch"];
export type PastLetter = Schemas["PastLetter"];
export type ContactKind = "invite" | "add";

export const pastKeys = { of: (jobId: string) => ["jobs", "past-candidates", jobId] as const };

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function findPastCandidates(jobId: string): Promise<PastMatches> {
  const { data } = await apiClient().GET("/api/v1/jobs/{job_id}/past-candidates", {
    params: { path: { job_id: jobId } },
  });
  return required(data);
}

/** Sends the email and asks them (`invite`), or adds them to the job and tells them (`add`). */
export async function contactPastCandidate(
  jobId: string,
  kind: ContactKind,
  body: PastLetter & { candidate_id: string },
  key: string,
): Promise<Schemas["PastContactResponse"]> {
  const options = {
    params: { path: { job_id: jobId }, header: { "Idempotency-Key": key } },
    body,
  };
  const { data } =
    kind === "invite"
      ? await apiClient().POST("/api/v1/jobs/{job_id}/past-candidates/invite", options)
      : await apiClient().POST("/api/v1/jobs/{job_id}/past-candidates/add", options);
  return required(data);
}
