import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

export type InterviewCostView = components["schemas"]["InterviewCostView"];
export type InterviewCosts = components["schemas"]["InterviewCosts"];
export type CostCurrency = components["schemas"]["CostCurrency"];

export const costKeys = {
  all: ["costs"] as const,
  interview: (id: string) => ["costs", "interview", id] as const,
};

/** Every interview's cost as a CSV file (a plain link: the gateway adds the session cookie). */
export const COSTS_EXPORT = "/api/v1/organization/costs/export";

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The costs didn't load");
  return data;
}

export async function getInterviewCost(id: string): Promise<InterviewCostView> {
  return required(
    (
      await apiClient().GET("/api/v1/interviews/{interview_id}/cost", {
        params: { path: { interview_id: id } },
      })
    ).data,
  );
}

export async function getCosts(): Promise<InterviewCosts> {
  return required((await apiClient().GET("/api/v1/organization/costs")).data);
}

export async function saveCurrency(body: {
  code: string;
  usd_rate: string;
  rate_date: string;
}): Promise<CostCurrency> {
  return required((await apiClient().PUT("/api/v1/organization/costs/currency", { body })).data);
}
