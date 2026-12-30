import { AdminDevNotice } from "@/admin/dev-notice";
import { can, type Session } from "@/auth/permissions";
import type { PageBodyProps } from "@/page/bodies";
import type { Me } from "./api";
import { InviteRecruiterButton, RecruitersOverview } from "./recruiters-page";

/** The Recruiters page's body and header action (C8-28): the admin's only. Development
 * sessions have no account behind them, so they see the notice instead. */

/** The reader as someone who can take over jobs; null if they may not manage any. */
export function jobManager(session: Session): Me | null {
  return can(session, "jobs.create") ? { id: session.user.id, name: session.user.name } : null;
}

export async function RecruitersBody({ session }: PageBodyProps) {
  return session.source === "dev" ? (
    <AdminDevNotice />
  ) : (
    <RecruitersOverview me={jobManager(session)} />
  );
}

export async function RecruitersActions({ session }: PageBodyProps) {
  return session.source === "dev" ? null : <InviteRecruiterButton />;
}
