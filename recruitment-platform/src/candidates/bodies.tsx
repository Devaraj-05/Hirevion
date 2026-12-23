import { AdminDevNotice } from "@/admin/dev-notice";
import type { PageBodyProps } from "@/page/bodies";
import { SearchPage } from "./search-page";

/** The page that searches every candidate (ADR-0125). A development session has no account behind
 * it, so it sees the notice instead. */
export async function CandidatesBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <SearchPage />;
}
