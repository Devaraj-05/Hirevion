import { getTranslations } from "next-intl/server";
import { AdminDevNotice } from "@/admin/dev-notice";
import { Forbidden } from "@/auth/forbidden";
import { can } from "@/auth/permissions";
import { requireRoute } from "@/auth/server";
import { InterviewQuestions } from "@/interviews/plan/interview-questions";
import { routeMetadata } from "@/page/guarded-page";
import { PageHeader } from "@/page/page-header";

export const generateMetadata = routeMetadata("/interviews/[id]/questions");

/** One interview's questions: its header names the candidate, so not a `guardedPage`. */
export default async function InterviewQuestionsPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const session = await requireRoute("/interviews/[id]/questions");
  if (!session) return <Forbidden />;
  if (session.source === "dev") {
    const titles = await getTranslations("routes");
    return (
      <>
        <PageHeader title={titles("interviewQuestions")} />
        <AdminDevNotice />
      </>
    );
  }
  const { id } = await params;
  return (
    <InterviewQuestions
      id={id}
      access={{
        library: can(session, "questions.view"),
        tests: can(session, "questions.manage"),
      }}
    />
  );
}
