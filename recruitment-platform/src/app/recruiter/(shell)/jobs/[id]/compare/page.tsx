import { getTranslations } from "next-intl/server";
import { AdminDevNotice } from "@/admin/dev-notice";
import { Forbidden } from "@/auth/forbidden";
import { requireRoute } from "@/auth/server";
import { ComparisonPage } from "@/comparison/comparison-page";
import { routeMetadata } from "@/page/guarded-page";
import { PageHeader } from "@/page/page-header";

export const generateMetadata = routeMetadata("/jobs/[id]/compare");

/** Candidates of one job side by side: its own header, so not a `guardedPage`. */
export default async function CompareCandidatesPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const session = await requireRoute("/jobs/[id]/compare");
  if (!session) return <Forbidden />;
  if (session.source === "dev") {
    const titles = await getTranslations("routes");
    return (
      <>
        <PageHeader title={titles("jobsCompare")} />
        <AdminDevNotice />
      </>
    );
  }
  return <ComparisonPage jobId={(await params).id} />;
}
