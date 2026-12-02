"use client";

import { KpiTile } from "@hirevion/ui";
import { useFormatter, useTranslations } from "next-intl";
import { useId } from "react";
import type { Kpi } from "./model";

/** The figures by the stage of hiring they count, read left to right as the pipeline runs. */
const STAGES: readonly { key: "people" | "screening" | "interviews" | "review"; kpis: Kpi[] }[] = [
  { key: "people", kpis: ["openJobs", "activeCandidates", "inPipeline"] },
  { key: "screening", kpis: ["screened", "shortlisted"] },
  { key: "interviews", kpis: ["interviewsScheduled", "liveInterviews", "completedInterviews"] },
  { key: "review", kpis: ["pendingReviews", "proctoringAlerts"] },
];

/** The PRD §10 figures; a figure whose module hasn't landed shows "no data yet". */
export function KpiGrid({ values }: { values: Partial<Record<Kpi, number>> }) {
  const t = useTranslations("dashboard.kpis");
  const format = useFormatter();
  const headingId = useId();
  return (
    <section aria-labelledby={headingId}>
      <h2 id={headingId} className="sr-only">
        {t("title")}
      </h2>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-[3fr_2fr_3fr_2fr]">
        {STAGES.map((stage) => (
          <section
            key={stage.key}
            aria-labelledby={`${headingId}-${stage.key}`}
            className="rounded-2xl border border-border/70 bg-surface px-5 pt-4 pb-5 shadow-[var(--shadow-md)]"
          >
            <h3
              id={`${headingId}-${stage.key}`}
              className="mb-3 font-medium text-[0.7rem] text-muted-foreground uppercase tracking-[0.08em]"
            >
              {t(`stages.${stage.key}`)}
            </h3>
            <div className="flex divide-x divide-border/70">
              {stage.kpis.map((kpi) => {
                const value = values[kpi];
                return (
                  <KpiTile
                    key={kpi}
                    label={t(kpi)}
                    value={value === undefined ? null : format.number(value)}
                    noDataLabel={t("noData")}
                    className="flex-1 content-between rounded-none border-0 bg-transparent px-4 py-0 shadow-none first:pl-0 last:pr-0"
                  />
                );
              })}
            </div>
          </section>
        ))}
      </div>
    </section>
  );
}
