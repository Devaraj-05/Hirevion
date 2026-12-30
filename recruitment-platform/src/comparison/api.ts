import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Candidates of one job side by side (audit Q84). Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type Comparison = Schemas["ComparisonResponse"];
export type Compared = Schemas["ComparedCandidate"];
export type ComparedScore = Schemas["ComparedScore"];
export type ComparedCoding = Schemas["ComparedCoding"];
export type ComparedIntegrity = Schemas["ComparedIntegrity"];

export const COMPARE_FEWEST = 2;
export const COMPARE_MOST = 4;

export const comparisonKeys = {
  of: (jobId: string, applications: readonly string[]) =>
    ["jobs", "comparison", jobId, ...applications] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

/** The page's address, with the candidates in the order to show them. */
export function comparisonHref(
  jobId: string,
  applications: readonly string[],
  options: { names?: boolean } = {},
): string {
  const query = new URLSearchParams(applications.map((id) => ["c", id]));
  if (options.names === false) query.set("names", "hidden");
  return `/jobs/${jobId}/compare?${query}`;
}

export async function getComparison(
  jobId: string,
  applications: readonly string[],
): Promise<Comparison> {
  const { data } = await apiClient().GET("/api/v1/jobs/{job_id}/comparison", {
    params: { path: { job_id: jobId }, query: { application: [...applications] } },
  });
  return required(data);
}

/** The same as CSV; it asks for a recent password. */
export async function exportComparison(
  jobId: string,
  applications: readonly string[],
  names: boolean,
): Promise<Blob> {
  const { data } = await apiClient().GET("/api/v1/jobs/{job_id}/comparison/export", {
    params: { path: { job_id: jobId }, query: { application: [...applications], names } },
    parseAs: "blob",
  });
  return required(data) as Blob;
}
