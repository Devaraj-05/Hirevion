import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Protected details candidates volunteer (audit Q95; ADR-0143): the organisation's settings and
 * figures about groups. There is no call for a person's answers, because there is no such route.
 * Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type ProtectedSettings = Schemas["ProtectedDetailsSettingsResponse"];
export type ProtectedSettingsUpdate = Schemas["ProtectedDetailsSettingsUpdate"];
export type QuestionKey = ProtectedSettings["questions"][number];
export type GroupFigures = Schemas["GroupFigures"];
export type FairnessQuestion = Schemas["FairnessQuestion"];
export type FairnessStep = Schemas["FairnessStep"];
export type FairnessGroup = Schemas["FairnessGroup"];
export type FairnessGap = Schemas["FairnessGap"];

export const fairnessKeys = {
  settings: ["organization", "protected-details"] as const,
  figures: (year: number) => ["analytics", "group-figures", year] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getProtectedSettings(): Promise<ProtectedSettings> {
  return required((await apiClient().GET("/api/v1/organization/protected-details")).data);
}

export async function saveProtectedSettings(
  body: ProtectedSettingsUpdate,
): Promise<ProtectedSettings> {
  return required((await apiClient().PUT("/api/v1/organization/protected-details", { body })).data);
}

export async function getGroupFigures(year: number): Promise<GroupFigures> {
  return required(
    (await apiClient().GET("/api/v1/analytics/group-figures", { params: { query: { year } } }))
      .data,
  );
}

/** The figures in the form a New York City bias audit uses, as CSV; asks for a recent password. */
export async function exportAuditFigures(year: number): Promise<Blob> {
  const { data } = await apiClient().GET("/api/v1/analytics/group-figures/audit", {
    params: { query: { year } },
    parseAs: "blob",
  });
  return required(data) as Blob;
}
