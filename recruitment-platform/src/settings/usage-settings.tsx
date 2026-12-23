"use client";

import { AiPanel, UsagePanel } from "@/admin/ai/ai-panel";

/** Settings > AI and usage (D5-3 SP-22): what was used against the platform's limits, and for
 * `admin.ai.manage` the monthly AI budget, what the AI runs on and each kind of call. */
export function UsageSettings({ managesAi }: { managesAi: boolean }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      {managesAi ? <AiPanel /> : null}
      <UsagePanel />
    </div>
  );
}
