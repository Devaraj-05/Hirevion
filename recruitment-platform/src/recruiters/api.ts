import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The admin's Recruiters page (C8-28): every recruiter with the work on the jobs they own, and
 * handing those jobs to someone else. Inviting, deactivating and reactivating one go through the users API (`@/admin/api`).
 * Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type Recruiter = Schemas["RecruiterResponse"];
export type RecruiterStatus = Recruiter["status"];
export type RecruitersPage = Schemas["RecruitersPage"];
export type RecruiterTotals = Schemas["RecruiterTotalsResponse"];

/** Someone who can take over jobs: the signed-in admin, who isn't in the list of recruiters. */
export interface Me {
  id: string;
  name: string;
}

/** The orders of the list. `attention` is the page's own: active recruiters first, and among
 * them whoever has most decisions waiting. */
export type RecruiterSort = "attention" | "name" | "awaiting_decision" | "last_active";

export const RECRUITER_STATUSES = ["active", "invited", "disabled"] as const;

export interface RecruiterQuery {
  status?: RecruiterStatus | undefined;
  q?: string | undefined;
  sort?: RecruiterSort | undefined;
  cursor?: string | null | undefined;
  limit?: number | undefined;
}

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function listRecruiters(query: RecruiterQuery = {}): Promise<RecruitersPage> {
  const { status, q, sort, cursor, limit } = query;
  return required(
    (
      await apiClient().GET("/api/v1/recruiters", {
        params: {
          query: {
            ...(status ? { status } : {}),
            ...(q ? { q } : {}),
            ...(sort ? { sort } : {}),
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

/** Every active recruiter by name, to choose from. */
export async function activeRecruiters(): Promise<Recruiter[]> {
  const found: Recruiter[] = [];
  let cursor: string | null = null;
  do {
    const page: RecruitersPage = await listRecruiters({
      status: "active",
      sort: "name",
      limit: 100,
      cursor,
    });
    found.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return found;
}

/** Gives all of a recruiter's jobs, with their interviews and candidates, to someone else. */
export async function reassignJobs(from: string, to: string): Promise<{ jobs: number }> {
  return required(
    (
      await apiClient().POST("/api/v1/recruiters/{user_id}/reassign-jobs", {
        params: { path: { user_id: from } },
        body: { recruiter_id: to },
      })
    ).data,
  );
}

export const recruiterKeys = {
  all: ["recruiters"] as const,
  list: ["recruiters", "list"] as const,
  active: ["recruiters", "active"] as const,
  detail: (id: string) => ["recruiters", "detail", id] as const,
};
