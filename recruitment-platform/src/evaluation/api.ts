import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The Evaluation page's own reads (C8-27); the rest comes from the interviews, review and
 * proctoring APIs. Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type Applications = Schemas["ApplicationsResponse"];
export type ApplicationRow = Schemas["ApplicationRow"];

/** The proctoring records the apps list is folded from: facts about the apps, not detections,
 * so the events list leaves them out. */
export const APP_RECORDS: ReadonlySet<string> = new Set([
  "PROCESS_INVENTORY",
  "APPLICATION_OPENED",
  "APPLICATION_CLOSED",
]);

/** The candidate's background apps: one row per run, when each opened and closed, which were
 * blocked. Each look is audited. */
export async function getApplications(id: string): Promise<Applications> {
  const { data } = await apiClient().GET("/api/v1/proctoring/{interview_id}/applications", {
    params: { path: { interview_id: id } },
  });
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export const evaluationPageKeys = {
  applications: (id: string) => ["evaluation", "applications", id] as const,
};

/** The page's address for a job, an interview, a tab and a moment of the recording. */
export function evaluationHref(parts: {
  job?: string | undefined;
  interview?: string | undefined;
  tab?: string | undefined;
  t?: number | undefined;
}): string {
  const params = new URLSearchParams();
  if (parts.job) params.set("job", parts.job);
  if (parts.interview) params.set("interview", parts.interview);
  if (parts.tab) params.set("tab", parts.tab);
  if (parts.t !== undefined) params.set("t", String(Math.max(0, Math.round(parts.t))));
  const query = params.toString();
  return query ? `/evaluation?${query}` : "/evaluation";
}
