import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** How the organisation's members sign in: two-step sign-in, single sign-on and SCIM provisioning
 * (ADR-0086, ADR-0087, ADR-0102). */

type Schemas = components["schemas"];
export type SecurityPolicy = Schemas["OrganizationSecurity"];
export type SsoSettings = Schemas["SsoSettings"];
export type SsoConnection = Schemas["SsoConnectionOut"];
export type SsoConnectionBody = Schemas["SsoConnectionIn"];
export type VerifiedDomain = Schemas["VerifiedDomainOut"];

export const securityKeys = {
  policy: ["organization", "security"] as const,
  sso: ["organization", "sso"] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getSecurity(): Promise<SecurityPolicy> {
  return required((await apiClient().GET("/api/v1/organization/security")).data);
}

export async function saveSecurity(body: SecurityPolicy): Promise<SecurityPolicy> {
  return required((await apiClient().PUT("/api/v1/organization/security", { body })).data);
}

export async function getSso(): Promise<SsoSettings> {
  return required((await apiClient().GET("/api/v1/organization/sso")).data);
}

export async function saveSsoConnection(body: SsoConnectionBody): Promise<SsoConnection> {
  return required((await apiClient().PUT("/api/v1/organization/sso/connection", { body })).data);
}

export async function removeSsoConnection(): Promise<void> {
  await apiClient().DELETE("/api/v1/organization/sso/connection");
}

export async function addSsoDomain(domain: string): Promise<VerifiedDomain> {
  return required(
    (await apiClient().POST("/api/v1/organization/sso/domains", { body: { domain } })).data,
  );
}

const domainPath = (id: string) => ({ params: { path: { domain_id: id } } });

export async function verifySsoDomain(id: string): Promise<VerifiedDomain> {
  return required(
    (await apiClient().POST("/api/v1/organization/sso/domains/{domain_id}/verify", domainPath(id)))
      .data,
  );
}

export async function removeSsoDomain(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/organization/sso/domains/{domain_id}", domainPath(id));
}

export async function issueScimToken(): Promise<string> {
  return required((await apiClient().POST("/api/v1/organization/scim/token")).data).token;
}

export async function revokeScimToken(): Promise<void> {
  await apiClient().DELETE("/api/v1/organization/scim/token");
}
