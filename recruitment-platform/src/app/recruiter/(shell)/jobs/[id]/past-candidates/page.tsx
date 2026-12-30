import { getTranslations } from "next-intl/server";
import { AdminDevNotice } from "@/admin/dev-notice";
import { Forbidden } from "@/auth/forbidden";
import { requireRoute } from "@/auth/server";
import { routeMetadata } from "@/page/guarded-page";
import { PageHeader } from "@/page/page-header";
import { PastCandidatesPage } from "@/past-candidates/past-candidates-page";

export const generateMetadata = routeMetadata("/jobs/[id]/past-candidates");

/** Past candidates who fit the job: its own header, so not a `guardedPage`. */
export default async function JobPastCandidatesPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const session = await requireRoute("/jobs/[id]/past-candidates");
  if (!session) return <Forbidden />;
  if (session.source === "dev") {
    const titles = await getTranslations("routes");
    return (
      <>
        <PageHeader title={titles("jobsPastCandidates")} />
        <AdminDevNotice />
      </>
    );
  }
  return <PastCandidatesPage jobId={(await params).id} />;
}
