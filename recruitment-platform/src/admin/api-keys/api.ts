import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The organisation's API keys (ADR-0063). */

export type ApiKeyView = components["schemas"]["ApiKeyView"];
export const SCOPES = ["jobs:read", "candidates:read", "interviews:read", "results:read"] as const;
export type Scope = (typeof SCOPES)[number];
export const apiKeyKeys = { all: ["organization", "api-keys"] as const };

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function listKeys(): Promise<ApiKeyView[]> {
  return required((await apiClient().GET("/api/v1/organization/api-keys")).data);
}

export async function createKey(body: {
  name: string;
  scopes: string[];
  expires_at: string | null;
}): Promise<{ api_key: ApiKeyView; key: string }> {
  return required((await apiClient().POST("/api/v1/organization/api-keys", { body })).data);
}

export async function revokeKey(id: string): Promise<ApiKeyView> {
  return required(
    (
      await apiClient().DELETE("/api/v1/organization/api-keys/{key_id}", {
        params: { path: { key_id: id } },
      })
    ).data,
  );
}
