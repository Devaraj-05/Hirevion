"use client";

import { Button, Input, Popover, PopoverContent, PopoverTrigger } from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronDown, UserRound } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useDeferredValue, useState } from "react";
import { interviewKeys, listInterviews } from "@/interviews/assigned-api";
import { heldAt } from "./finished-interviews";
import { ScoreText } from "./score";

const PICKER_LIMIT = 20;

/**
 * A searchable menu of the job's finished interviews (C8-27): each candidate with when they took
 * it and the AI's score. `name` is the chosen candidate's, once their interview has loaded.
 * Without a job it lists every finished interview the reader reaches (an interviewer, who can't
 * list jobs).
 */
export function CandidatePicker({
  jobId,
  interviewId,
  name,
  onChoose,
}: {
  jobId: string | undefined;
  interviewId: string | undefined;
  name: string | undefined;
  onChoose: (interview: { id: string; job_id: string }) => void;
}) {
  const t = useTranslations("evaluation.candidate");
  const format = useFormatter();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const q = useDeferredValue(search.trim());
  const query = {
    ...(jobId ? { job_id: jobId } : {}),
    status_group: "finished" as const,
    ...(q ? { q } : {}),
    limit: PICKER_LIMIT,
  };
  const found = useQuery({
    queryKey: [...interviewKeys.list, "picker", query],
    queryFn: () => listInterviews(query),
    enabled: open,
    placeholderData: keepPreviousData,
  });
  const title = interviewId ? (name ?? t("loading")) : t("choose");
  const items = found.data?.items ?? [];

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setSearch("");
      }}
    >
      <PopoverTrigger asChild>
        <Button
          variant="secondary"
          className="max-w-full"
          aria-label={t("button", { name: title })}
        >
          <UserRound className="text-muted-foreground" aria-hidden />
          <span className="truncate">{title}</span>
          <ChevronDown className="text-muted-foreground" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-96 max-w-[calc(100vw-2rem)] p-1.5">
        <Input
          type="search"
          aria-label={t("search")}
          placeholder={t("search")}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          className="mb-1.5"
        />
        <fieldset aria-busy={found.isFetching} className="grid max-h-80 min-w-0 overflow-y-auto">
          <legend className="sr-only">{t("list")}</legend>
          {items.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                setOpen(false);
                setSearch("");
                onChoose({ id: item.id, job_id: item.job_id });
              }}
              aria-current={item.id === interviewId ? "true" : undefined}
              className="grid min-h-11 w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 rounded-md px-2.5 py-1.5 text-left transition-colors hover:bg-surface-muted aria-[current]:bg-surface-muted"
            >
              <span className="grid min-w-0">
                <span className="truncate text-sm">{item.candidate.name}</span>
                <span className="truncate text-muted-foreground text-xs tabular-nums">
                  {format.dateTime(heldAt(item), { dateStyle: "medium", timeStyle: "short" })}
                </span>
              </span>
              <span className="text-sm">
                {item.overall_score === null || item.overall_score === undefined ? (
                  <span className="text-muted-foreground text-xs">{t("notScored")}</span>
                ) : (
                  <ScoreText score={item.overall_score} />
                )}
              </span>
            </button>
          ))}
          {found.isSuccess && items.length === 0 ? (
            <p className="px-2.5 py-2 text-muted-foreground text-sm">{t("empty")}</p>
          ) : null}
        </fieldset>
      </PopoverContent>
    </Popover>
  );
}
