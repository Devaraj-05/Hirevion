"use client";

import { useFormatter, useTranslations } from "next-intl";
import { useCallback } from "react";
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
