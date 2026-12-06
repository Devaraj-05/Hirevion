import { AdminDevNotice } from "@/admin/dev-notice";
import { can } from "@/auth/permissions";
import type { PageBodyProps } from "@/page/bodies";
import { InterviewsOverview } from "./interviews-page";

/** The Interviews page's body (C8-26). Development sessions have no account behind them, so
 * they see the notice instead. */

export async function InterviewsBody({ session }: PageBodyProps) {
  if (session.source === "dev") return <AdminDevNotice />;
  return (
    <InterviewsOverview
      canSeeFigures={can(session, "dashboard.view")}
      canPickJob={can(session, "jobs.view")}
      canManage={can(session, "interviews.manage")}
      canReview={can(session, "reports.interview.view")}
    />
  );
}
