import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

export type Health = components["schemas"]["Health"];
export type SecurityGroup = components["schemas"]["SecurityGroup"];

export async function getHealth(): Promise<Health> {
  const data = (await apiClient().GET("/api/v1/platform/health")).data;
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getSecurity(): Promise<SecurityGroup[]> {
  const data = (await apiClient().GET("/api/v1/platform/security")).data;
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}
