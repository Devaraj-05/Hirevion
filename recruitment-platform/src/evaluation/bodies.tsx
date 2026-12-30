import { AdminDevNotice } from "@/admin/dev-notice";
import { can } from "@/auth/permissions";
import type { PageBodyProps } from "@/page/bodies";
import { EvaluationOverview } from "./evaluation-page";

/** The Evaluation page's body (C8-27). Development sessions have no account behind them, so
 * they see the notice instead. */
export async function EvaluationBody({ session }: PageBodyProps) {
  if (session.source === "dev") return <AdminDevNotice />;
  const events = can(session, "reports.proctoring.view");
  return (
    <EvaluationOverview
      access={{
        pickJob: can(session, "jobs.view"),
        events,
        reviewEvents: events && can(session, "interviews.manage"),
        modifyScores: can(session, "reports.score.modify"),
        rerun: can(session, "admin.ai.manage"),
        manage: can(session, "interviews.manage"),
        candidates: can(session, "candidates.view"),
        manageCandidates: can(session, "candidates.manage"),
        feedback: can(session, "reports.candidate.view"),
        release: can(session, "reports.release"),
        costs: can(session, "admin.usage.view"),
      }}
    />
  );
}
