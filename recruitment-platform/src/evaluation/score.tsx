"use client";

import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useCallback } from "react";
import type { InterviewSummary } from "@/interviews/assigned-api";
import { scoreBand } from "@/interviews/report-model";

const DASH = "—";

/** The AI's overall score with one decimal and its band in words (Strong, Good, Mixed, Weak);
 * a dash before there is one. */
export function ScoreText({ score }: { score: number | null | undefined }) {
  const t = useTranslations("interviews.table.bands");
  const format = useFormatter();
  const band = scoreBand(score);
  if (score === null || score === undefined || !band) return DASH;
  return (
    <span className="whitespace-nowrap">
      <span className="font-medium tabular-nums">
        {format.number(score, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}
      </span>{" "}
      <span className="text-muted-foreground text-xs">{t(band)}</span>
    </span>
  );
}

/** What an interview's overall score is known to be: enough to show it, or say why there's none. */
export type ScoreStanding = Pick<
  InterviewSummary,
  "overall_score" | "withheld_reason" | "score_hidden"
>;

/**
 * An interview's overall score wherever one is listed (C9, Q70): the number with its band, or
 * "Not enough to score" with the reason, never a zero and never the provisional number. While
 * the reader is scoring the interview by themselves it's hidden from them (Q73). `none` is what
 * shows before there is anything to say.
 */
export function OverallScore({ of, none = DASH }: { of: ScoreStanding; none?: ReactNode }) {
  const t = useTranslations("evaluation.withheld");
  if (of.score_hidden) {
    return <span className="text-muted-foreground text-xs">{t("hidden")}</span>;
  }
  if (of.overall_score !== null && of.overall_score !== undefined) {
    return <ScoreText score={of.overall_score} />;
  }
  if (of.withheld_reason) {
    return (
      <span className="grid gap-0.5 whitespace-normal">
        <span className="text-sm">{t("title")}</span>
        <span className="text-muted-foreground text-xs">{t(`short.${of.withheld_reason}`)}</span>
      </span>
    );
  }
  return none;
}

/** A length in words: 8 s, 5 min, 5 min 30 s, 1 h 5 min. */
export function useDuration(): (ms: number) => string {
  const t = useTranslations("evaluation.duration");
  return useCallback(
    (ms: number) => {
      const total = Math.max(0, Math.round(ms / 1000));
      if (total < 60) return t("seconds", { seconds: total });
      const hours = Math.floor(total / 3600);
      const minutes = Math.floor((total % 3600) / 60);
      const seconds = total % 60;
      if (hours > 0) return t("hours", { hours, minutes });
      return seconds === 0 ? t("minutes", { minutes }) : t("minutesSeconds", { minutes, seconds });
    },
    [t],
  );
}
