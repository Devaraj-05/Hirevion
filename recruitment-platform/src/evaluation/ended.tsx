"use client";

import { CircleAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import type { InterviewSummary } from "@/interviews/assigned-api";

/** The ways an interview can end before it has run its course. */
const EARLY = [
  "candidate_ended",
  "candidate_unwell",
  "no_response",
  "left_early",
  "technical",
  "abandoned",
] as const;
type Early = (typeof EARLY)[number];

export function endedEarly(reason: string | null | undefined): reason is Early {
  return (EARLY as readonly string[]).includes(reason ?? "");
}

/** Why the interview ended early, near the top of its evaluation (Q46): whether the candidate
 * stopped, felt unwell or was cut off changes how everything below reads. */
export function EndedNotice({ reason }: { reason: InterviewSummary["ended_reason"] }) {
  const t = useTranslations("evaluation.ended");
  if (!endedEarly(reason)) return null;
  return (
    <div className="flex items-start gap-3 rounded-xl bg-warning-subtle px-4 py-3 text-sm">
      <CircleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
      <p>
        <span className="font-medium">{t(`title.${reason}`)}</span> {t(`text.${reason}`)}
      </p>
    </div>
  );
}
