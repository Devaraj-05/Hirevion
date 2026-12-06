"use client";

import {
  Button,
  EmptyState,
  Input,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Skeleton,
} from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BriefcaseBusiness, ChevronDown } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useDeferredValue, useState } from "react";
import { getJob, listJobs } from "@/jobs/api";
import { keys as jobKeys } from "@/jobs/queries";
import { Figures } from "@/ui/figures";
import { getDashboard, interviewKeys } from "./assigned-api";
import { InterviewsTable } from "./interviews-table";

const PICKER_LIMIT = 20;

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

  return (
    <div className="grid gap-6">
      {canSeeFigures ? <InterviewFigures jobId={jobId} /> : null}
      {canPickJob ? (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <JobPicker jobId={jobId} />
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

/** A searchable menu of the reader's jobs; the choice goes in the address. */
function JobPicker({ jobId }: { jobId: string | undefined }) {
  const t = useTranslations("interviews.overview");
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const q = useDeferredValue(search.trim());
  const chosen = useQuery({
    queryKey: jobKeys.job(jobId ?? ""),
    queryFn: () => getJob(jobId ?? ""),
    enabled: Boolean(jobId),
  });
  const title = jobId ? (chosen.data?.title ?? t("loadingJob")) : t("allJobs");
  const jobs = useQuery({
    queryKey: ["jobs", "list", "picker", q],
    queryFn: () => listJobs({ ...(q ? { q } : {}), limit: PICKER_LIMIT }),
    enabled: open,
    placeholderData: keepPreviousData,
  });

  function choose(next: string | null) {
    setOpen(false);
    setSearch("");
    router.replace(next ? `${pathname}?job=${encodeURIComponent(next)}` : pathname, {
      scroll: false,
    });
  }

  const items = jobs.data?.items ?? [];
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="secondary" className="max-w-full" aria-label={t("job", { name: title })}>
          <BriefcaseBusiness className="text-muted-foreground" aria-hidden />
          <span className="truncate">{title}</span>
          <ChevronDown className="text-muted-foreground" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 p-1.5">
        <Input
          type="search"
          aria-label={t("search")}
          placeholder={t("search")}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          className="mb-1.5"
        />
        <button
          type="button"
          onClick={() => choose(null)}
          aria-current={jobId ? undefined : "true"}
          className="flex min-h-9 w-full items-center rounded-md px-2.5 text-left text-sm transition-colors hover:bg-surface-muted aria-[current]:font-medium"
        >
          {t("allJobs")}
        </button>
        <fieldset aria-busy={jobs.isFetching} className="grid max-h-72 min-w-0 overflow-y-auto">
          <legend className="sr-only">{t("jobs")}</legend>
          {items.map((job) => (
            <button
              key={job.id}
              type="button"
              onClick={() => choose(job.id)}
              aria-current={job.id === jobId ? "true" : undefined}
              className="grid min-h-11 w-full rounded-md px-2.5 py-1.5 text-left transition-colors hover:bg-surface-muted aria-[current]:bg-surface-muted"
            >
              <span className="truncate text-sm">{job.title}</span>
              <span className="text-muted-foreground text-xs tabular-nums">{job.reference}</span>
            </button>
          ))}
          {jobs.isSuccess && items.length === 0 ? (
            <p className="px-2.5 py-2 text-muted-foreground text-sm">{t("noJobs")}</p>
          ) : null}
        </fieldset>
      </PopoverContent>
    </Popover>
  );
}
