"use client";

import { Skeleton } from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { FinishedInterviews } from "@/evaluation/finished-interviews";
import { JobPicker } from "@/jobs/job-picker";
import { Figures } from "@/ui/figures";
import { Segmented } from "@/ui/segmented";
import { getDashboard, interviewKeys } from "./assigned-api";
import { InterviewsTable } from "./interviews-table";

/**
 * The Interviews page (C8-26): how the reader's interviews stand (Scheduled, In progress,
 * Completed, Selected, Rejected) for all their jobs or the chosen one, then the interviews. It
 * opens on those awaiting a decision (C8-44), longest waiting first: deciding is what a recruiter
 * comes back for. The job and the view are kept in the address (`?job=&view=all`). A reader who
 * can't list jobs (an interviewer) gets every interview they review instead.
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
  // Only a reader who may open evaluations has something to decide from.
  const view = canReview && search.get("view") !== "all" ? "awaiting" : "all";
  const router = useRouter();
  const pathname = usePathname();
  const go = (job: string | undefined, next: "awaiting" | "all") => {
    const query = new URLSearchParams();
    if (job) query.set("job", job);
    if (next === "all" && canReview) query.set("view", "all");
    // Another list starts at its first page, with as many rows as before.
    const size = search.get("size");
    if (size) query.set("size", size);
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  };
  const waiting = useDashboard(jobId, canSeeFigures).data?.pending_reviews;

  return (
    <div className="grid gap-6">
      {canSeeFigures ? <InterviewFigures jobId={jobId} /> : null}
      {canPickJob ? (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <JobPicker jobId={jobId} allJobs onChoose={(next) => go(next ?? undefined, view)} />
            {canReview ? (
              <Segmented
                label={t("view")}
                value={view}
                onChange={(next) => go(jobId, next)}
                options={[
                  { value: "awaiting", label: t("awaiting"), count: waiting },
                  { value: "all", label: t("all") },
                ]}
              />
            ) : null}
          </div>
          {view === "awaiting" ? (
            <FinishedInterviews jobId={jobId} awaiting />
          ) : (
            <InterviewsTable jobId={jobId} canManage={canManage} canReview={canReview} />
          )}
        </>
      ) : (
        <InterviewsTable canManage={canManage} canReview={canReview} />
      )}
    </div>
  );
}

function useDashboard(jobId: string | undefined, enabled = true) {
  const query = jobId ? { job: jobId } : {};
  return useQuery({
    queryKey: [...interviewKeys.dashboard, query],
    queryFn: () => getDashboard(query),
    placeholderData: keepPreviousData,
    enabled,
  });
}

function InterviewFigures({ jobId }: { jobId: string | undefined }) {
  const t = useTranslations("interviews.overview");
  const figures = useDashboard(jobId);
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
