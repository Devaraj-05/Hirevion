"use client";

import { EmptyState, Skeleton } from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BriefcaseBusiness } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { JobPicker } from "@/jobs/job-picker";
import { Figures } from "@/ui/figures";
import { getDashboard, interviewKeys } from "./assigned-api";
import { InterviewsTable } from "./interviews-table";

/**
 * The Interviews page (C8-26): how the reader's interviews stand (Scheduled, In progress,
 * Completed, Selected, Rejected) for all their jobs or the chosen one, then that job's
 * candidates. The job is kept in the address (`?job=`). A reader who can't list jobs (an
 * interviewer) gets every interview they review instead.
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
  const jobId = useSearchParams().get("job") || undefined;
  const router = useRouter();
  const pathname = usePathname();

  return (
    <div className="grid gap-6">
      {canSeeFigures ? <InterviewFigures jobId={jobId} /> : null}
      {canPickJob ? (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <JobPicker
              jobId={jobId}
              allJobs
              onChoose={(next) =>
                router.replace(next ? `${pathname}?job=${encodeURIComponent(next)}` : pathname, {
                  scroll: false,
                })
              }
            />
          </div>
          {jobId ? (
            <InterviewsTable jobId={jobId} canManage={canManage} canReview={canReview} />
          ) : (
            <div className="surface-card px-6 py-10">
              <EmptyState
                className="border-0 py-6"
                icon={<BriefcaseBusiness />}
                title={t("choose")}
                description={t("chooseHint")}
              />
            </div>
          )}
        </>
      ) : (
        <InterviewsTable canManage={canManage} canReview={canReview} />
      )}
    </div>
  );
}

function InterviewFigures({ jobId }: { jobId: string | undefined }) {
  const t = useTranslations("interviews.overview");
  const query = jobId ? { job: jobId } : {};
  const figures = useQuery({
    queryKey: [...interviewKeys.dashboard, query],
    queryFn: () => getDashboard(query),
    placeholderData: keepPreviousData,
  });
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
