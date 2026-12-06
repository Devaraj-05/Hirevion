"use client";

import { Button, Input, Popover, PopoverContent, PopoverTrigger } from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BriefcaseBusiness, ChevronDown } from "lucide-react";
import { useTranslations } from "next-intl";
import { useDeferredValue, useState } from "react";
import { getJob, listJobs } from "./api";
import { keys } from "./queries";

const PICKER_LIMIT = 20;

/**
 * A searchable menu of the reader's jobs, twenty at a time by title or reference (C8-26; shared
 * with the Evaluation page in C8-27). `allJobs` adds the choice of none, named All jobs; without
 * it no choice reads "Choose a job". The page keeps the choice in its address.
 */
export function JobPicker({
  jobId,
  onChoose,
  allJobs = false,
}: {
  jobId: string | undefined;
  onChoose: (jobId: string | null) => void;
  allJobs?: boolean;
}) {
  const t = useTranslations("jobs.picker");
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const q = useDeferredValue(search.trim());
  const chosen = useQuery({
    queryKey: keys.job(jobId ?? ""),
    queryFn: () => getJob(jobId ?? ""),
    enabled: Boolean(jobId),
  });
  const title = jobId
    ? (chosen.data?.title ?? t("loadingJob"))
    : allJobs
      ? t("allJobs")
      : t("choose");
  const jobs = useQuery({
    queryKey: ["jobs", "list", "picker", q],
    queryFn: () => listJobs({ ...(q ? { q } : {}), limit: PICKER_LIMIT }),
    enabled: open,
    placeholderData: keepPreviousData,
  });

  function choose(next: string | null) {
    setOpen(false);
    setSearch("");
    onChoose(next);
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
        {allJobs ? (
          <button
            type="button"
            onClick={() => choose(null)}
            aria-current={jobId ? undefined : "true"}
            className="flex min-h-9 w-full items-center rounded-md px-2.5 text-left text-sm transition-colors hover:bg-surface-muted aria-[current]:font-medium"
          >
            {t("allJobs")}
          </button>
        ) : null}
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
