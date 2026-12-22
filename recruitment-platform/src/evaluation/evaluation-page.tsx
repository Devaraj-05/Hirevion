"use client";

import { isApiProblem } from "@hirevion/api-client";
import { EmptyState, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, SearchX } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { getInterview, interviewKeys, interviewsHref } from "@/interviews/assigned-api";
import { JobPicker } from "@/jobs/job-picker";
import { evaluationHref, queueOf } from "./api";
import { CandidatePicker } from "./candidate-picker";
import { FinishedInterviews } from "./finished-interviews";
import { InterviewEvaluation } from "./interview-evaluation";
import { QueueNav } from "./queue-nav";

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
 * The Evaluation page (C8-27, owner 2026-12-05): the finished interviews, of every job or the
 * chosen one, and then one of them to study: the summary, the conversation, the proctoring and
 * the code. All of it is kept in the address (`?job=&interview=&tab=&t=`), so a link from the
 * Interviews table or the job's Evaluation tab opens the same view. Opened from the Interviews
 * page's queue (`&queue=`), it leads back there and steps through it (ADR-0105).
 */
export function EvaluationOverview({ access }: { access: EvaluationAccess }) {
  const t = useTranslations("evaluation");
  const router = useRouter();
  const search = useSearchParams();
  const jobId = search.get("job") || undefined;
  const interviewId = search.get("interview") || undefined;
  const queue = queueOf(search.get("queue"));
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
  } else {
    body = <FinishedInterviews jobId={jobId} />;
  }

  return (
    <div className="grid gap-6">
      {interviewId && queue ? (
        <Link
          href={interviewsHref({ job: queue === "job" ? jobId : undefined })}
          className="-mb-3 -ml-1 flex w-fit items-center gap-0.5 text-accent text-sm hover:underline"
        >
          <ChevronLeft className="size-4" aria-hidden />
          {t("queue.back")}
        </Link>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <fieldset className="flex min-w-0 flex-wrap items-center gap-3">
          <legend className="sr-only">{t("pickers")}</legend>
          {access.pickJob ? (
            <JobPicker jobId={jobId} allJobs onChoose={(next) => go({ job: next ?? undefined })} />
          ) : null}
          <CandidatePicker
            jobId={jobId}
            interviewId={interviewId}
            name={interview.data?.candidate.name}
            onChoose={(chosen) => go({ job: jobId ?? chosen.job_id, interview: chosen.id })}
          />
        </fieldset>
        {interviewId ? <QueueNav interviewId={interviewId} jobId={jobId} queue={queue} /> : null}
      </div>
      {body}
    </div>
  );
}
