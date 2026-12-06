import { AdminDevNotice } from "@/admin/dev-notice";
import type { PageBodyProps } from "@/page/bodies";
import { InviteRecruiterButton, RecruitersOverview } from "./recruiters-page";

/** The Recruiters page's body and header action (C8-28): the admin's only. Development
 * sessions have no account behind them, so they see the notice instead. */

export async function RecruitersBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <RecruitersOverview />;
}

export async function RecruitersActions({ session }: PageBodyProps) {
  return session.source === "dev" ? null : <InviteRecruiterButton />;
}
