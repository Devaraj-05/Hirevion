import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

export type AiPage = components["schemas"]["AiPage"];
export type AiConfiguration = components["schemas"]["AiConfiguration"];
export type AiVectors = components["schemas"]["Vectors"];
export type Usage = components["schemas"]["Usage"];

export const aiKeys = {
  page: ["organization", "ai"] as const,
  usage: ["organization", "usage"] as const,
  platform: ["platform", "ai"] as const,
  quotas: (organizationId: string) => ["platform", "quotas", organizationId] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

/** `background`: read again by a timer, which is no sign that somebody is there. */
export async function getAiPage(background = false): Promise<AiPage> {
  const headers: Record<string, string> = background ? { "X-Hirevion-Background": "1" } : {};
  return required((await apiClient().GET("/api/v1/organization/ai", { headers })).data);
}

export async function saveAlertPercent(percent: number) {
  return required(
    (
      await apiClient().PUT("/api/v1/organization/ai", {
        body: { budget_alert_percent: percent },
      })
    ).data,
  );
}

export async function getUsage(): Promise<Usage> {
  return required((await apiClient().GET("/api/v1/organization/usage")).data);
}

export async function getPlatformAi(): Promise<AiConfiguration> {
  return required((await apiClient().GET("/api/v1/platform/ai")).data);
}

export async function getQuotas(organizationId: string): Promise<Usage> {
  return required(
    (
      await apiClient().GET("/api/v1/platform/organizations/{organization_id}/quotas", {
        params: { path: { organization_id: organizationId } },
      })
    ).data,
  );
}

export async function saveQuotas(organizationId: string, limits: Record<string, string | null>) {
  return required(
    (
      await apiClient().PUT("/api/v1/platform/organizations/{organization_id}/quotas", {
        params: { path: { organization_id: organizationId } },
        body: { limits },
      })
    ).data,
  );
}
