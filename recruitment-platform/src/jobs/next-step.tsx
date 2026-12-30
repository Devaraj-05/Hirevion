"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { getDashboard, interviewKeys } from "@/interviews/assigned-api";
import { getScreeningSummary } from "@/screening/api";
import { keys as screeningKeys } from "@/screening/keys";
import type { Job, JobStatus } from "./api";

/** What the reader may do for the job; a step they can't take is never offered. */
export interface MayDo {
  /** `candidates.manage`: uploading and ranking. */
  rank: boolean;
  /** `interviews.manage`. */
  schedule: boolean;
  /** `reports.interview.view`: opening evaluations to decide from. */
  decide: boolean;
}

interface Standing {
  status: JobStatus;
  resumes: number;
  interviews: number;
  /** Interviews held that nobody has decided. */
  awaiting: number;
  eligible: number;
  unranked: number;
}

export type Step = "decide" | "schedule" | "rank" | "upload";

/**
 * The one thing to do next for a job: the work furthest along comes first, since somebody has
 * waited longest there. A closed job only has decisions left. Null when nothing waits on the
 * reader.
 */
export function nextStep(now: Standing, may: MayDo): { step: Step; count: number } | null {
  if (may.decide && now.awaiting > 0) return { step: "decide", count: now.awaiting };
  if (now.status === "closed" || now.status === "archived") return null;
  if (may.schedule && now.eligible > 0 && now.interviews === 0) {
    return { step: "schedule", count: now.eligible };
  }
  if (may.rank && now.unranked > 0) return { step: "rank", count: now.unranked };
  if (may.rank && now.resumes === 0) return { step: "upload", count: 0 };
  return null;
}

function hrefOf(step: Step, jobId: string): string {
  const id = encodeURIComponent(jobId);
  if (step === "decide") return `/interviews?job=${id}`;
  if (step === "schedule") return `/jobs/${id}?tab=ranking&bucket=eligible`;
  return `/jobs/${id}?tab=${step === "rank" ? "ranking" : "resumes"}`;
}

/** The next step under the job's pipeline, as a sentence and the link that takes it. It is a
 * help: while a count is missing it says nothing rather than something wrong. */
export function NextStep({
  job,
  may,
  canSeeRanking,
}: {
  job: Job;
  may: MayDo;
  /** `candidates.view`: the screening summary. */
  canSeeRanking: boolean;
}) {
  const t = useTranslations("jobs.nextStep");
  const summary = useQuery({
    queryKey: screeningKeys.summary(job.id),
    queryFn: () => getScreeningSummary(job.id),
    enabled: canSeeRanking,
  });
  const query = { job: job.id };
  const figures = useQuery({
    queryKey: [...interviewKeys.dashboard, query],
    queryFn: () => getDashboard(query),
    enabled: may.decide,
  });
  if ((canSeeRanking && !summary.data) || (may.decide && figures.isPending)) return null;
  const next = nextStep(
    {
      status: job.status,
      resumes: job.resumes,
      interviews: job.interviews,
      awaiting: figures.data?.pending_reviews ?? 0,
      eligible: summary.data?.buckets?.eligible ?? 0,
      unranked: summary.data?.unranked ?? 0,
    },
    may,
  );
  if (!next) return null;
  return (
    <p className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 border-separator border-t pt-3 text-sm">
      <span className="sr-only">{t("label")}</span>
      <span className="tabular-nums">{t(`${next.step}.says`, { count: next.count })}</span>
      <Link
        href={hrefOf(next.step, job.id)}
        className="inline-flex items-center gap-1 font-medium text-accent hover:underline focus-visible:underline"
      >
        {t(`${next.step}.act`)}
        <ArrowRight className="size-4" aria-hidden />
      </Link>
    </p>
  );
}
