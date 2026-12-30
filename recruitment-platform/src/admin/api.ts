import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/**
 * The administration pages' calls (ADR-0014). Failures are thrown as `ApiProblem`s; creates take
 * an `Idempotency-Key` that a form generates once per submission and reuses when it retries.
 */

type Schemas = components["schemas"];
export type User = Schemas["UserResponse"];
export type UserInvite = Schemas["UserInvite"];
export type Role = Schemas["RoleResponse"];
export type OrganizationProfile = Schemas["OrganizationProfileResponse"];
export type OrganizationProfileUpdate = Schemas["OrganizationProfileUpdate"];
export type OrganizationListing = Schemas["OrganizationListingResponse"];
export type OrganizationCreate = Schemas["OrganizationCreate"];

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

/** Filters a page leaves out are `undefined`; empty ones are dropped before the request. */
export interface OrganizationQuery {
  status?: OrganizationListing["status"] | undefined;
  q?: string | undefined;
  limit?: number | undefined;
  cursor?: string | null | undefined;
}

/** The API answers every success with a body; a missing one is a bug, not a state to handle. */
function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

function idempotent(key: string) {
  return { header: { "Idempotency-Key": key } };
}

type Defined<T> = { [K in keyof T]?: Exclude<T[K], undefined> };

function cleanQuery<T extends object>(query: T): Defined<T> {
  return Object.fromEntries(
    Object.entries(query).filter(
      ([, value]) => value !== undefined && value !== null && value !== "",
    ),
  ) as Defined<T>;
}

// Users

export async function inviteUser(body: UserInvite, key: string): Promise<User> {
  return required(
    (await apiClient().POST("/api/v1/users", { body, params: idempotent(key) })).data,
  );
}

export async function disableUser(id: string): Promise<User> {
  return required(
    (
      await apiClient().POST("/api/v1/users/{user_id}/disable", {
        params: { path: { user_id: id } },
      })
    ).data,
  );
}

export async function enableUser(id: string): Promise<User> {
  return required(
    (
      await apiClient().POST("/api/v1/users/{user_id}/enable", {
        params: { path: { user_id: id } },
      })
    ).data,
  );
}

export async function resendInvitation(id: string): Promise<void> {
  await apiClient().POST("/api/v1/users/{user_id}/invitation", {
    params: { path: { user_id: id } },
  });
}

// Roles

export async function listRoles(): Promise<Role[]> {
  const { data } = await apiClient().GET("/api/v1/roles");
  return data ?? [];
}

// The platform's organisations

export async function listOrganizations(
  query: OrganizationQuery = {},
): Promise<Page<OrganizationListing>> {
  return required(
    (
      await apiClient().GET("/api/v1/platform/organizations", {
        params: { query: cleanQuery(query) },
      })
    ).data,
  );
}

export async function createOrganization(
  body: OrganizationCreate,
  key: string,
): Promise<OrganizationListing> {
  return required(
    (await apiClient().POST("/api/v1/platform/organizations", { body, params: idempotent(key) }))
      .data,
  );
}

export async function suspendOrganization(
  id: string,
  reason: string | null,
): Promise<OrganizationListing> {
  return required(
    (
      await apiClient().POST("/api/v1/platform/organizations/{organization_id}/suspend", {
        params: { path: { organization_id: id } },
        body: { reason },
      })
    ).data,
  );
}

export async function reactivateOrganization(id: string): Promise<OrganizationListing> {
  return required(
    (
      await apiClient().POST("/api/v1/platform/organizations/{organization_id}/reactivate", {
        params: { path: { organization_id: id } },
      })
    ).data,
  );
}

export async function inviteOrganizationAdmin(
  id: string,
  body: { name: string; email: string },
): Promise<void> {
  await apiClient().POST("/api/v1/platform/organizations/{organization_id}/admins", {
    params: { path: { organization_id: id } },
    body,
  });
}

// The organisation itself

export async function getOrganization(): Promise<OrganizationProfile> {
  return required((await apiClient().GET("/api/v1/organization")).data);
}

export async function updateOrganization(
  body: OrganizationProfileUpdate,
): Promise<OrganizationProfile> {
  return required((await apiClient().PATCH("/api/v1/organization", { body })).data);
}

export type CandidateAccess = Schemas["CandidateAccessSettings"];
export type CandidateAccessChanges = Schemas["CandidateAccessUpdate"];

/** How candidates take their interviews: the new-device code (SP-07c), and whether recruiters
 * may offer a browser instead of the Windows app (ADR-0164). */
export async function getCandidateAccess() {
  return required((await apiClient().GET("/api/v1/organization/candidate-access")).data);
}

/** Saves what is sent; the rest stays. */
export async function saveCandidateAccess(changes: CandidateAccessChanges) {
  return required(
    (
      await apiClient().PUT("/api/v1/organization/candidate-access", {
        body: changes,
      })
    ).data,
  );
}
