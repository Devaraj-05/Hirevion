import { AdminDevNotice } from "@/admin/dev-notice";
import { can } from "@/auth/permissions";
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
    </div>
  );
}
