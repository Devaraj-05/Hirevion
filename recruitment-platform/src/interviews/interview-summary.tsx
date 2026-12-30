"use client";

import { Button, cn, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { AiLimits } from "@/evaluation/ai-limits";
import { analyticsKeys, getInterviewAnalytics } from "./analytics-api";
import { splitDuration } from "./analytics-model";
import { evaluationKeys, getEvaluation } from "./evaluation-api";
import { type IntegrityLevel, integrityLevel, type ScoreBand, scoreBand } from "./report-model";

const BAND_TONE: Record<ScoreBand, string> = {
  strong: "bg-success-subtle text-success",
  good: "bg-accent-subtle text-accent-subtle-foreground",
  mixed: "bg-warning-subtle text-warning",
  weak: "bg-danger-subtle text-danger",
};

const LEVEL_DOT: Record<IntegrityLevel, string> = {
  clean: "bg-success",
  concerns: "bg-warning",
  serious: "bg-danger",
};

/**
 * The interview at a glance (C8-19, owner 2026-12-04: "clear and user friendly reports"): the
 * AI's overall score in words, the integrity level and how the interview went, above the tabs.
 * The AI's score is its assessment only; the decision stays with the people hiring.
 */
export function InterviewSummary({
  interviewId,
  reportHref,
}: {
  interviewId: string;
  /** The printable report, or none (on the report itself). */
  reportHref: string | null;
}) {
  const t = useTranslations("interviews.summary");
  const withheld = useTranslations("evaluation.withheld");
  const format = useFormatter();
  const analytics = useQuery({
    queryKey: analyticsKeys.detail(interviewId),
    queryFn: () => getInterviewAnalytics(interviewId),
  });
  const evaluation = useQuery({
    queryKey: evaluationKeys.detail(interviewId),
    queryFn: () => getEvaluation(interviewId),
  });
  if (analytics.isPending || evaluation.isPending) return <Skeleton className="h-32 w-full" />;
  const body = evaluation.data?.evaluation;
  const overall = body?.overall_score ?? null;
  const band = scoreBand(overall);
  const counts = analytics.data?.integrity?.counts ?? null;
  const level = integrityLevel(counts);
  const length = splitDuration(analytics.data?.duration_ms ?? null);
  const questions = analytics.data?.questions ?? [];
  const plannedMinutes = analytics.data?.planned_minutes ?? 0;
  const answered = questions.filter((question) => question.status === "answered").length;

  return (
    <section
      aria-label={t("label")}
      className="surface-card grid gap-5 p-5 md:grid-cols-[repeat(3,minmax(0,1fr))_auto] md:items-center"
    >
      <div className="grid gap-1">
        <p className="text-muted-foreground text-xs uppercase tracking-[0.08em]">{t("ai")}</p>
        {overall !== null && band ? (
          <>
            <p className="flex items-baseline gap-2">
              <span className="font-semibold text-3xl tabular-nums tracking-tight">
                {format.number(overall, { maximumFractionDigits: 1 })}
              </span>
              <span className="text-muted-foreground text-sm">{t("outOfTen")}</span>
              <span className={cn("rounded-full px-2 py-0.5 font-medium text-xs", BAND_TONE[band])}>
                {t(`bands.${band}`)}
              </span>
            </p>
            <p className="text-muted-foreground text-xs">{t("aiNote")}</p>
            <AiLimits about="interview" />
          </>
        ) : body?.withheld_reason ? (
          <>
            <p className="font-semibold text-lg">{withheld("title")}</p>
            <p className="text-muted-foreground text-xs">
              {withheld(`plain.${body.withheld_reason}`)}
            </p>
          </>
        ) : (
          <p className="text-muted-foreground text-sm">
            {t(`state.${evaluation.data?.state ?? "none"}`)}
          </p>
        )}
      </div>
      <div className="grid gap-1">
        <p className="text-muted-foreground text-xs uppercase tracking-[0.08em]">
          {t("integrity")}
        </p>
        {level ? (
          <>
            <p className="flex items-center gap-2 font-semibold text-lg">
              <span aria-hidden className={cn("size-2.5 rounded-full", LEVEL_DOT[level])} />
              {t(`levels.${level}`)}
            </p>
            <p className="text-muted-foreground text-xs tabular-nums">
              {t("counts", { critical: counts?.CRITICAL ?? 0, warning: counts?.WARNING ?? 0 })}
            </p>
          </>
        ) : (
          <p className="text-muted-foreground text-sm">{t("integrityHidden")}</p>
        )}
      </div>
      <div className="grid gap-1">
        <p className="text-muted-foreground text-xs uppercase tracking-[0.08em]">
          {t("interview")}
        </p>
        <p className="font-semibold text-lg tabular-nums">
          {length
            ? t("length", { ...length, planned: plannedMinutes })
            : t("plannedOnly", { planned: plannedMinutes })}
        </p>
        <p className="text-muted-foreground text-xs tabular-nums">
          {t("answered", { answered, total: questions.length })}
        </p>
      </div>
      {reportHref ? (
        <Button asChild variant="secondary" size="sm" className="justify-self-start">
          <Link href={reportHref}>
            <FileText aria-hidden className="size-4" />
            {t("report")}
          </Link>
        </Button>
      ) : null}
    </section>
  );
}
