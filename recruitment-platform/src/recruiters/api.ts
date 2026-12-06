import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The admin's Recruiters page (C8-28): every recruiter with the work on the jobs they own.
 * Inviting, deactivating and reactivating one go through the users API (`@/admin/api`).
 * Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type Recruiter = Schemas["RecruiterResponse"];
export type RecruiterStatus = Recruiter["status"];
export type RecruitersPage = Schemas["RecruitersPage"];
export type RecruiterTotals = Schemas["RecruiterTotalsResponse"];

export const RECRUITER_STATUSES = ["active", "invited", "disabled"] as const;

export interface RecruiterQuery {
  status?: RecruiterStatus | undefined;
  q?: string | undefined;
  cursor?: string | null | undefined;
  limit?: number | undefined;
}

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function listRecruiters(query: RecruiterQuery = {}): Promise<RecruitersPage> {
  const { status, q, cursor, limit } = query;
  return required(
    (
      await apiClient().GET("/api/v1/recruiters", {
        params: {
          query: {
            ...(status ? { status } : {}),
            ...(q ? { q } : {}),
            ...(cursor ? { cursor } : {}),
            ...(limit ? { limit } : {}),
          },
        },
      })
    ).data,
  );
}

export async function getRecruiter(id: string): Promise<Recruiter> {
  return required(
    (
      await apiClient().GET("/api/v1/recruiters/{user_id}", {
        params: { path: { user_id: id } },
      })
    ).data,
  );
}

export const recruiterKeys = {
  all: ["recruiters"] as const,
  list: ["recruiters", "list"] as const,
  detail: (id: string) => ["recruiters", "detail", id] as const,
};
