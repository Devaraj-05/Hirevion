import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The organisation's interview defaults and rules (SP-06, C9): what the Schedule dialog starts
 * from and Settings > Interviews changes. The interview templates have no pages in the web app
 * (C8-25); the API keeps them. */

type Schemas = components["schemas"];
export type InterviewDefaults = Schemas["InterviewDefaults"];
export type InterviewDefaultsUpdate = Schemas["InterviewDefaultsUpdate"];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getInterviewDefaults(): Promise<InterviewDefaults> {
  return required((await apiClient().GET("/api/v1/interview-defaults")).data);
}

/** Changes the settings sent and leaves the rest. */
export async function saveInterviewDefaults(
  body: InterviewDefaultsUpdate,
): Promise<InterviewDefaults> {
  return required((await apiClient().PUT("/api/v1/interview-defaults", { body })).data);
}

export const defaultsKey = ["interview-defaults"] as const;
