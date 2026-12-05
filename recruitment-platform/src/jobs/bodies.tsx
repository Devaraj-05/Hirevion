import { AdminDevNotice } from "@/admin/dev-notice";
import { can } from "@/auth/permissions";
import type { PageBodyProps } from "@/page/bodies";
import { JobsTable } from "./jobs-table";
import { UploadJobsButton } from "./upload-jobs";

/** The Jobs page's body and header action (C8-24). Development sessions have no account
 * behind them, so they see the notice instead. */

export async function JobsBody({ session }: PageBodyProps) {
  if (session.source === "dev") return <AdminDevNotice />;
  return (
    <JobsTable
      canCreate={can(session, "jobs.create")}
      canSeeRecruiters={can(session, "admin.users.manage")}
    />
  );
}

export async function JobsActions({ session }: PageBodyProps) {
  if (session.source === "dev" || !can(session, "jobs.create")) return null;
  return <UploadJobsButton />;
}
