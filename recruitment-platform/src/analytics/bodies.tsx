import { AdminDevNotice } from "@/admin/dev-notice";
import { can } from "@/auth/permissions";
import { CostAverages } from "@/costs/cost-averages";
import { GroupFigures } from "@/fairness/group-figures";
import type { PageBodyProps } from "@/page/bodies";
import { AnalyticsFilters } from "./analytics-filters";
import { AnalyticsFigures } from "./analytics-page";

/** The hiring figures (SP-21; PRD §73, §74, §106), back since ADR-0126. */
export async function AnalyticsBody({ session }: PageBodyProps) {
  if (session.source === "dev") return <AdminDevNotice />;
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <AnalyticsFilters />
      <AnalyticsFigures live canExport={can(session, "reports.export")} />
      {can(session, "admin.usage.view") ? <CostAverages /> : null}
      {/* For organisation admins only, and not under the filters: figures for a team or a job could
          point at a person (ADR-0143). */}
      {can(session, "admin.organization.manage") ? (
        <GroupFigures thisYear={new Date().getUTCFullYear()} />
      ) : null}
    </div>
  );
}
