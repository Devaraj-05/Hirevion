import { AdminDevNotice } from "@/admin/dev-notice";
import { can } from "@/auth/permissions";
import type { PageBodyProps } from "@/page/bodies";
import { CandidateRequests } from "./requests-page";
import { SearchPage } from "./search-page";

/** The page that searches every candidate (ADR-0125). A development session has no account behind
 * it, so it sees the notice instead. */
export async function CandidatesBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <SearchPage />;
}

/** What candidates asked for in the portal (ADR-0022, ADR-0126). */
export async function CandidateRequestsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? (
    <AdminDevNotice />
  ) : (
    <CandidateRequests
      canManage={can(session, "candidates.requests.manage")}
      canErase={can(session, "admin.retention.manage")}
    />
  );
}
