import { AnalyticsFigures } from "@/analytics/analytics-page";
import { can } from "@/auth/permissions";
import { DashboardFigures } from "@/dashboard/dashboard-figures";
import { DashboardFilters } from "@/dashboard/dashboard-filters";
import { LivePipeline } from "@/dashboard/live-pipeline";
import { PipelineBoard } from "@/dashboard/pipeline-board";
import type { PageBodyProps } from "./bodies";

/** Page bodies built from feature components; their data arrives with the owning sub-projects. */

/** The analytics page (A6 SP-21): the dashboard's filters over every analytics figure. */
export function AnalyticsBody({ session }: PageBodyProps) {
  return (
    <div className="flex flex-col gap-6">
      <DashboardFilters />
      <AnalyticsFigures
        live={session.source !== "dev"}
        canExport={can(session, "reports.export")}
      />
    </div>
  );
}

export function DashboardBody({ session }: PageBodyProps) {
  const live = session.source !== "dev";
  return (
    <div className="flex flex-col gap-6">
      <DashboardFilters />
      <DashboardFigures live={live} />
      {live && can(session, "candidates.view") ? <LivePipeline /> : <PipelineBoard columns={{}} />}
    </div>
  );
}
