import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

export type PolicyView = components["schemas"]["ProctoringPolicyView"];
export type PolicySettings = components["schemas"]["ProctoringSettings"];
export type AppRule = components["schemas"]["Rule"];
export type RuleBody = components["schemas"]["RuleBody"];
export type AppCategory = components["schemas"]["Category"];
export type CategoryBody = components["schemas"]["CategoryBody"];

export const proctoringKeys = {
  policy: ["organization", "proctoring-policy"] as const,
  rules: ["organization", "app-rules"] as const,
  categories: ["platform", "app-categories"] as const,
  platformRules: ["platform", "app-rules"] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getPolicy(): Promise<PolicyView> {
  return required((await apiClient().GET("/api/v1/organization/proctoring-policy")).data);
}

export async function savePolicy(settings: PolicySettings): Promise<PolicySettings> {
  return required(
    (await apiClient().PUT("/api/v1/organization/proctoring-policy", { body: settings })).data,
  );
}

export async function listRules(): Promise<AppRule[]> {
  return required((await apiClient().GET("/api/v1/organization/app-rules")).data);
}

export async function createRule(body: RuleBody): Promise<AppRule> {
  return required((await apiClient().POST("/api/v1/organization/app-rules", { body })).data);
}

export async function setRuleEnabled(id: string, enabled: boolean): Promise<AppRule> {
  return required(
    (
      await apiClient().PATCH("/api/v1/organization/app-rules/{rule_id}", {
        params: { path: { rule_id: id } },
        body: { enabled },
      })
    ).data,
  );
}

export async function deleteRule(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/organization/app-rules/{rule_id}", {
    params: { path: { rule_id: id } },
  });
}

export async function listCategories(): Promise<AppCategory[]> {
  return required((await apiClient().GET("/api/v1/platform/app-categories")).data);
}

export async function saveCategory(body: CategoryBody): Promise<AppCategory> {
  return required((await apiClient().PUT("/api/v1/platform/app-categories", { body })).data);
}

export async function listPlatformRules(): Promise<AppRule[]> {
  return required((await apiClient().GET("/api/v1/platform/app-rules")).data);
}

export async function createPlatformRule(body: RuleBody): Promise<AppRule> {
  return required((await apiClient().POST("/api/v1/platform/app-rules", { body })).data);
}

export async function deletePlatformRule(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/platform/app-rules/{rule_id}", {
    params: { path: { rule_id: id } },
  });
}
