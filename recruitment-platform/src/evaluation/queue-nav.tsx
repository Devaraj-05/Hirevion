"use client";

import { Button, cn } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import type { KeyboardEvent, ReactNode } from "react";
import { type InterviewSummary, listInterviews } from "@/interviews/assigned-api";
import { evaluationHref, type Queue } from "./api";

/** The API's largest page: the list the reader steps through holds this many. */
const LIST_LIMIT = 100;

/**
 * Previous and Next through the list an evaluation was opened from (ADR-0105): the interviews
 * awaiting a decision (`queue`), else the job's finished ones. The list is read once, when the
 * page opens, and then kept: a decision takes an interview off the queue, but the reader's place
 * in it, and the way back, stay. An interview outside the list has no neighbours to offer.
 */
export function QueueNav({
  interviewId,
  jobId,
  queue,
}: {
  interviewId: string;
  jobId: string | undefined;
  queue: Queue | undefined;
}) {
  const t = useTranslations("evaluation.queue");
  const router = useRouter();
  const query = {
    ...(jobId && queue !== "all" ? { job_id: jobId } : {}),
    status_group: queue ? ("awaiting" as const) : ("finished" as const),
    limit: LIST_LIMIT,
  };
  const list = useQuery({
    // Not under the interviews' own keys, which every decision invalidates.
    queryKey: ["evaluation", "queue", query],
    queryFn: () => listInterviews(query),
    staleTime: Number.POSITIVE_INFINITY,
    refetchOnMount: "always",
  });
  const items = list.data?.items ?? [];
  const index = items.findIndex((item) => item.id === interviewId);
  if (index < 0 || items.length < 2) return null;
  const previous = items[index - 1];
  const next = items[index + 1];

  function open(item: InterviewSummary | undefined) {
    if (item) {
      router.push(evaluationHref({ job: jobId && item.job_id, interview: item.id, queue }));
    }
  }
  // Only while a button here has the focus: anywhere else the arrow keys scroll the page.
  function onKeyDown(event: KeyboardEvent) {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    open(event.key === "ArrowUp" ? previous : next);
  }
  const step = (label: string, item: InterviewSummary | undefined, icon: ReactNode) => (
    // `aria-disabled` rather than `disabled`: at either end the button keeps the focus.
    <Button
      variant="secondary"
      aria-disabled={item ? undefined : true}
      aria-label={item ? t("to", { step: label, name: item.candidate.name }) : label}
      className={cn(!item && "cursor-default opacity-50 hover:bg-surface")}
      onClick={() => open(item)}
      onKeyDown={onKeyDown}
    >
      {icon}
      {label}
    </Button>
  );

  const total = items.length;
  return (
    <nav aria-label={t("label")} className="ms-auto flex items-center gap-2">
      <p role="status" className="me-1 text-muted-foreground text-sm tabular-nums">
        {list.data?.next_cursor
          ? t("positionMore", { index: index + 1, total })
          : t("position", { index: index + 1, total })}
      </p>
      {step(t("previous"), previous, <ArrowUp aria-hidden />)}
      {step(t("next"), next, <ArrowDown aria-hidden />)}
    </nav>
  );
}
