"use client";

import { isApiProblem } from "@hirevion/api-client";
import { EmptyState, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { BriefcaseBusiness, SearchX } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { getInterview, interviewKeys } from "@/interviews/assigned-api";
import { JobPicker } from "@/jobs/job-picker";
import { evaluationHref } from "./api";
import { CandidatePicker } from "./candidate-picker";
import { FinishedInterviews } from "./finished-interviews";
import { InterviewEvaluation } from "./interview-evaluation";

/** What the reader may do on the page; the API checks each again. */
export interface EvaluationAccess {
  /** `jobs.view`: the job picker (an interviewer, who can't list jobs, picks a candidate only). */
  pickJob: boolean;
  /** `reports.proctoring.view`: the Proctoring tab. */
  events: boolean;
  /** `interviews.manage` as well: confirming or dismissing events. */
  reviewEvents: boolean;
  /** `reports.score.modify`. */
  modifyScores: boolean;
  /** `admin.ai.manage` and `reports.analytics.view`, for the evaluation card's extras. */
  rerun: boolean;
  measure: boolean;
}

/**
 * The Evaluation page (C8-27, owner 2026-12-05): choose a job, then one of its candidates whose
 * interview has ended, and study that interview: the summary, the conversation, the proctoring
 * and the code. All of it is kept in the address (`?job=&interview=&tab=&t=`), so a link from
 * the Interviews table or the job's Evaluation tab opens the same view.
 */
export function EvaluationOverview({ access }: { access: EvaluationAccess }) {
  const t = useTranslations("evaluation");
  const router = useRouter();
  const search = useSearchParams();
  const jobId = search.get("job") || undefined;
  const interviewId = search.get("interview") || undefined;
  const interview = useQuery({
    queryKey: interviewKeys.detail(interviewId ?? ""),
    queryFn: () => getInterview(interviewId ?? ""),
    enabled: Boolean(interviewId),
  });
  const go = (parts: { job?: string | undefined; interview?: string | undefined }) =>
    router.replace(evaluationHref(parts), { scroll: false });

  let body: ReactNode;
  if (interviewId) {
    if (interview.isPending) {
      body = <Skeleton className="h-64 w-full rounded-2xl" />;
    } else if (interview.isError || !interview.data) {
      const missing = isApiProblem(interview.error) && interview.error.status === 404;
      body = (
        <EmptyState
          icon={<SearchX />}
          title={missing ? t("notFound") : t("loadFailed")}
          description={missing ? t("notFoundHint") : t("loadFailedHint")}
        />
      );
    } else {
      body = (
        <InterviewEvaluation
          key={interview.data.id}
          interview={interview.data}
          jobId={jobId}
          access={access}
        />
      );
    }
  } else if (access.pickJob && !jobId) {
    body = (
      <div className="surface-card px-6 py-10">
        <EmptyState
          className="border-0 py-6"
          icon={<BriefcaseBusiness />}
          title={t("chooseJob")}
          description={t("chooseJobHint")}
        />
      </div>
    );
  } else {
    body = <FinishedInterviews jobId={jobId} />;
  }

  return (
    <div className="grid gap-6">
      <fieldset className="flex min-w-0 flex-wrap items-center gap-3">
        <legend className="sr-only">{t("pickers")}</legend>
        {access.pickJob ? (
          <JobPicker jobId={jobId} onChoose={(next) => go({ job: next ?? undefined })} />
        ) : null}
        {!access.pickJob || jobId ? (
          <CandidatePicker
            jobId={jobId}
            interviewId={interviewId}
            name={interview.data?.candidate.name}
            onChoose={(chosen) => go({ job: jobId ?? chosen.job_id, interview: chosen.id })}
          />
        ) : null}
      </fieldset>
      {body}
    </div>
  );
}
