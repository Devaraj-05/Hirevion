import { getTranslations } from "next-intl/server";
import { AdminDevNotice } from "@/admin/dev-notice";
import { Forbidden } from "@/auth/forbidden";
import { can } from "@/auth/permissions";
import { requireRoute } from "@/auth/server";
import { JobPage } from "@/jobs/job-page";
import { routeMetadata } from "@/page/guarded-page";
import { PageHeader } from "@/page/page-header";
import { jobManager } from "@/recruiters/bodies";

export const generateMetadata = routeMetadata("/jobs/[id]");

/** One job: its own header (the job's title), so not a `guardedPage`. */
export default async function JobDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const session = await requireRoute("/jobs/[id]");
  if (!session) return <Forbidden />;
  if (session.source === "dev") {
    const titles = await getTranslations("routes");
    return (
      <>
        <PageHeader title={titles("jobsDetail")} />
        <AdminDevNotice />
      </>
    );
  }
  const { id } = await params;
  return (
    <JobPage
      id={id}
      canEdit={can(session, "jobs.create")}
      canViewCandidates={can(session, "candidates.view")}
      canManageCandidates={can(session, "candidates.manage")}
      canManageInterviews={can(session, "interviews.manage")}
      canViewInterviews={can(session, "interviews.view")}
      canReviewInterviews={can(session, "reports.interview.view")}
      admin={can(session, "admin.users.manage") ? jobManager(session) : null}
    />
  );
}
