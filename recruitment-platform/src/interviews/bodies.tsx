import { AdminDevNotice } from "@/admin/dev-notice";
import type { PageBodyProps } from "@/page/bodies";
import { InterviewsTable } from "./interviews-table";

/** The interviews pages' bodies (SP-07a). Development sessions have no account behind them, so
 * they see the notice instead. */

export async function InterviewsBody({ session, params }: PageBodyProps) {
  if (session.source === "dev") return <AdminDevNotice />;
  const status = params.get("status");
  const group = status === "live" || status === "completed" ? status : "upcoming";
  return <InterviewsTable statusGroup={group} />;
}
