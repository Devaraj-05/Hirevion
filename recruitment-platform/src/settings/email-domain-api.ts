import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The check of the domain emails come from (ADR-0154). */

export type DomainCheck = components["schemas"]["DomainCheckView"];

export const emailDomainKey = ["mail", "domain-check"] as const;

/** `fresh` looks again now; otherwise what was found within the hour. */
export async function checkEmailDomain(fresh: boolean): Promise<DomainCheck> {
  const { data } = await apiClient().GET("/api/v1/mail/domain-check", {
    params: { query: { fresh } },
  });
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}
