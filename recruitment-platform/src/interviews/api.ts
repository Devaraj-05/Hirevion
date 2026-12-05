import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The organisation's interview defaults (SP-06): the Schedule dialog's starting length. The
 * interview templates have no pages in the web app (C8-25); the API keeps them. */

type Schemas = components["schemas"];
export type InterviewDefaults = Schemas["InterviewDefaults"];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getInterviewDefaults(): Promise<InterviewDefaults> {
  return required((await apiClient().GET("/api/v1/interview-defaults")).data);
}
