"use client";

import { Skeleton } from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { FinishedInterviews } from "@/evaluation/finished-interviews";
import { JobPicker } from "@/jobs/job-picker";
import { SectionTabs } from "@/page/section-tabs";
import { Figures } from "@/ui/figures";
import { getDashboard, interviewKeys, interviewsHref } from "./assigned-api";
import { InterviewsTable } from "./interviews-table";

/**
 * The Interviews page (C8-26): how the reader's interviews stand (Scheduled, In progress,
 * Completed, Selected, Rejected) for all their jobs or the chosen one, then the interviews
 * awaiting a decision, the page's home (ADR-0105), or every one of them (`?view=all`). The job
 * is kept in the address too (`?job=`). A reader who can't list jobs (an interviewer) or open
 * evaluations gets every interview they reach instead.
 */
export function InterviewsOverview({
  canSeeFigures,
  canPickJob = true,
  canManage,
  canReview,
}: {
  canSeeFigures: boolean;
  canPickJob?: boolean;
  canManage: boolean;
  canReview: boolean;
}) {
  const t = useTranslations("interviews.overview");
  const search = useSearchParams();
  const jobId = search.get("job") || undefined;
  const hasQueue = canPickJob && canReview;
  const view = search.get("view") === "all" ? "all" : undefined;
  const router = useRouter();
  const figures = useInterviewFigures(jobId, canSeeFigures);
  const waiting = figures.data?.pending_reviews;

  return (
    <div className="grid gap-6">
      {canSeeFigures ? <InterviewFigures figures={figures} /> : null}
      {canPickJob ? (
        <div className="flex flex-wrap items-center gap-3">
          <JobPicker
            jobId={jobId}
            allJobs
            onChoose={(next) =>
              router.replace(interviewsHref({ job: next ?? undefined, view }), { scroll: false })
            }
          />
        </div>
      ) : null}
      <div>
        {hasQueue ? (
          <SectionTabs
            label={t("views")}
            tabs={[
              {
                href: interviewsHref({ job: jobId }),
                label:
                  waiting === undefined ? t("awaiting") : t("awaitingCount", { count: waiting }),
                active: view === undefined,
              },
              {
                href: interviewsHref({ job: jobId, view: "all" }),
                label: t("all"),
                active: view === "all",
              },
            ]}
          />
        ) : null}
        {hasQueue && view === undefined ? (
          <FinishedInterviews jobId={jobId} awaiting />
        ) : (
          <InterviewsTable jobId={jobId} canManage={canManage} canReview={canReview} />
        )}
      </div>
    </div>
  );
}

function useInterviewFigures(jobId: string | undefined, enabled: boolean) {
  const query = jobId ? { job: jobId } : {};
  return useQuery({
    queryKey: [...interviewKeys.dashboard, query],
    queryFn: () => getDashboard(query),
    placeholderData: keepPreviousData,
    enabled,
  });
}

function InterviewFigures({ figures }: { figures: ReturnType<typeof useInterviewFigures> }) {
  const t = useTranslations("interviews.overview");
  const data = figures.data;
  if (!data) return figures.isError ? null : <Skeleton className="h-[4.25rem] w-full" />;
  return (
    <Figures
      label={t("figures")}
      items={[
        { key: "scheduled", label: t("scheduled"), value: data.interviews_scheduled },
        { key: "live", label: t("live"), value: data.live_interviews },
        { key: "completed", label: t("completed"), value: data.completed_interviews },
        { key: "selected", label: t("selected"), value: data.selected ?? 0 },
        { key: "rejected", label: t("rejected"), value: data.rejected ?? 0 },
      ]}
    />
  );
}
