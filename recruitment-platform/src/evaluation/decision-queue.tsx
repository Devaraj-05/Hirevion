"use client";

import { Button } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { type InterviewSummary, interviewKeys, listInterviews } from "@/interviews/assigned-api";
import { evaluationHref } from "./api";

/** The most of the queue read at once: enough to walk through in a sitting. */
const QUEUE_MAX = 100;

/**
 * The interviews awaiting a decision, as steps through their evaluations (C8-44): where this one
 * stands among them, the one before and the one after. Once this one is decided it leaves the
 * queue, and Next is the one that has waited longest.
 */
export function DecisionQueue({ interviewId }: { interviewId: string }) {
  const t = useTranslations("evaluation.queue");
  const filter = { status_group: "awaiting" as const };
  const queue = useQuery({
    queryKey: [...interviewKeys.list, filter, "queue"],
    queryFn: () => listInterviews({ ...filter, limit: QUEUE_MAX }),
  });
  const items = queue.data?.items;
  if (!items) return null;
  const more = Boolean(queue.data?.next_cursor);
  const at = items.findIndex((item) => item.id === interviewId);
  const previous = at > 0 ? items[at - 1] : undefined;
  const next = at === -1 ? items[0] : items[at + 1];
  if (at === -1 && !next) return <p className="text-muted-foreground text-sm">{t("empty")}</p>;
  const total = more ? t("many", { count: items.length }) : String(items.length);
  return (
    <nav aria-label={t("label")} className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
      <span className="text-muted-foreground tabular-nums">
        {at === -1
          ? t("left", { count: items.length, total })
          : t("position", { position: at + 1, total })}
      </span>
      <div className="flex gap-2">
        {at === -1 ? null : <Step to={previous} direction="previous" />}
        <Step to={next} direction="next" />
      </div>
    </nav>
  );
}

function Step({
  to,
  direction,
}: {
  to: InterviewSummary | undefined;
  direction: "previous" | "next";
}) {
  const t = useTranslations("evaluation.queue");
  const words = (
    <>
      {direction === "previous" ? <ChevronLeft className="size-4" aria-hidden /> : null}
      {t(direction)}
      {direction === "next" ? <ChevronRight className="size-4" aria-hidden /> : null}
    </>
  );
  const key = direction === "next" ? "J" : "K";
  if (!to) {
    return (
      <Button variant="secondary" size="sm" aria-keyshortcuts={key} disabled>
        {words}
      </Button>
    );
  }
  return (
    <Button asChild variant="secondary" size="sm">
      <Link
        href={evaluationHref({ job: to.job_id, interview: to.id })}
        aria-label={t(`${direction}Named`, { name: to.candidate.name })}
        aria-keyshortcuts={key}
      >
        {words}
      </Link>
    </Button>
  );
}
