import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Connections to the organisation's applicant tracking system (ADR-0064, ADR-0065). */

type Schemas = components["schemas"];
export type IntegrationView = Schemas["IntegrationView"];
export type RunView = Schemas["RunView"];
export type ConnectionTest = Schemas["ConnectionTest"];
export type NewIntegration = Schemas["NewIntegration"];
export type IntegrationChanges = Schemas["IntegrationChanges"];

export const integrationKeys = {
  all: ["organization", "integrations"] as const,
  runs: (id: string) => ["organization", "integrations", id, "runs"] as const,
  test: (id: string) => ["organization", "integrations", id, "test"] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const one = (id: string) => ({ params: { path: { integration_id: id } } });

export async function listIntegrations(): Promise<IntegrationView[]> {
  return required((await apiClient().GET("/api/v1/organization/integrations")).data);
}

export async function createIntegration(body: NewIntegration): Promise<IntegrationView> {
  return required((await apiClient().POST("/api/v1/organization/integrations", { body })).data);
}

export async function updateIntegration(
  id: string,
  body: IntegrationChanges,
): Promise<IntegrationView> {
  return required(
    (
      await apiClient().PATCH("/api/v1/organization/integrations/{integration_id}", {
        ...one(id),
        body,
      })
    ).data,
  );
}

export async function removeIntegration(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/organization/integrations/{integration_id}", one(id));
}

export async function syncIntegration(id: string): Promise<RunView> {
  return required(
    (await apiClient().POST("/api/v1/organization/integrations/{integration_id}/sync", one(id)))
      .data,
  );
}

/** Signs in to the ATS and reads one record of each part; changes nothing here or there. */
export async function testIntegration(id: string): Promise<ConnectionTest> {
  return required(
    (await apiClient().POST("/api/v1/organization/integrations/{integration_id}/test", one(id)))
      .data,
  );
}

export async function listRuns(id: string): Promise<RunView[]> {
  return required(
    (await apiClient().GET("/api/v1/organization/integrations/{integration_id}/runs", one(id)))
      .data,
  );
}
