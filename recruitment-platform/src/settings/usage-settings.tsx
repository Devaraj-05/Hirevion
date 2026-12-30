"use client";

import { AiPanel, UsagePanel } from "@/admin/ai/ai-panel";
import { CostCurrencySettings } from "@/costs/currency-settings";

/** Settings > AI and usage (D5-3 SP-22): what was used against the platform's limits, and for
 * `admin.ai.manage` the monthly AI budget, what the AI runs on, each kind of call and the currency
 * interviews' costs are shown in. */
export function UsageSettings({
  managesAi,
  seesCosts,
}: {
  managesAi: boolean;
  seesCosts: boolean;
}) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      {managesAi ? <AiPanel /> : null}
      {managesAi && seesCosts ? <CostCurrencySettings /> : null}
      <UsagePanel />
    </div>
  );
}
