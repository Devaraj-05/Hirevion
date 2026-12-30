import { getTranslations } from "next-intl/server";
import { AdminDevNotice } from "@/admin/dev-notice";
import { Forbidden } from "@/auth/forbidden";
import { requireRoute } from "@/auth/server";
import { routeMetadata } from "@/page/guarded-page";
import { PageHeader } from "@/page/page-header";
import { jobManager } from "@/recruiters/bodies";
import { RecruiterPage } from "@/recruiters/recruiter-page";

export const generateMetadata = routeMetadata("/recruiters/[id]");

/** One recruiter: their own header (their name), so not a `guardedPage`. */
export default async function RecruiterDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const session = await requireRoute("/recruiters/[id]");
  if (!session) return <Forbidden />;
  if (session.source === "dev") {
    const titles = await getTranslations("routes");
    return (
      <>
        <PageHeader title={titles("recruitersDetail")} />
        <AdminDevNotice />
      </>
    );
  }
  const { id } = await params;
  return <RecruiterPage id={id} me={jobManager(session)} />;
}
