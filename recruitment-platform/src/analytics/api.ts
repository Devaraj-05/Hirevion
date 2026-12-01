import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

export type AnalyticsSummary = components["schemas"]["AnalyticsSummary"];
export type AnalyticsKpi = components["schemas"]["Kpi"];
export type ExportTable =
  | "funnel"
  | "jobs"
  | "skills"
  | "recruiters"
  | "proctoring"
  | "daily"
  | "kpis"
  | "impact";

export const analyticsKeys = { all: ["analytics"] as const };

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The analytics didn't load");
  return data;
}

function cleaned(query: Record<string, string | undefined>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(query).filter((entry): entry is [string, string] => Boolean(entry[1])),
  );
}

export async function getAnalytics(
  query: Record<string, string | undefined> = {},
): Promise<AnalyticsSummary> {
  return required(
    (await apiClient().GET("/api/v1/analytics", { params: { query: cleaned(query) } })).data,
  );
}

/** The CSV download for one table under the page's filters (a plain link: the gateway sends
 * /api/* to the backend with the session cookie). */
export function exportHref(table: ExportTable, query: Record<string, string | undefined>): string {
  const params = new URLSearchParams({ ...cleaned(query), table });
  return `/api/v1/analytics/export?${params.toString()}`;
}
