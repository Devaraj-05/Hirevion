"use client";

import { useQuery } from "@tanstack/react-query";
import { PenLine } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { evaluationHref } from "@/evaluation/api";
import { listWaitingSheets, scoringKeys } from "./api";

/** The interviews a colleague asked the reader to score, on top of the evaluation list. Nothing
 * shows when there are none, or while that isn't known. */
export function WaitingForMyScores() {
  const t = useTranslations("scoring.waiting");
  const waiting = useQuery({ queryKey: scoringKeys.waiting, queryFn: listWaitingSheets });
  const items = waiting.data ?? [];
  if (items.length === 0) return null;
  return (
    <section
      aria-label={t("title", { count: items.length })}
      className="surface-card grid gap-2 px-5 py-4 text-sm"
    >
      <p className="flex items-center gap-2 font-medium">
        <PenLine className="size-4 text-muted-foreground" aria-hidden />
        {t("title", { count: items.length })}
      </p>
      <ul className="grid gap-1">
        {items.map((item) => (
          <li key={item.id} className="flex flex-wrap items-baseline gap-x-2">
            <Link
              href={evaluationHref({ interview: item.interview_id })}
              className="font-medium text-accent hover:underline"
            >
              {item.candidate_name}
            </Link>
            <span>{item.job_title}</span>
            {item.requested_by_name ? (
              <span className="text-muted-foreground text-xs">
                {t("askedBy", { name: item.requested_by_name })}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
