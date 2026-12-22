"use client";

import { Badge, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { evaluationKeys, getCalibration } from "@/interviews/evaluation-api";
import { agreementLevel } from "@/interviews/evaluation-model";

/** The agreement of the scores people give on an evaluation's own page, where the AI's are in
 * view (SP-10). Less telling than the blind scores above it, so it says so. */
export function OpenAgreement() {
  const t = useTranslations("interviews.evaluation.agreement");
  const stats = useQuery({ queryKey: evaluationKeys.calibration, queryFn: getCalibration });
  if (stats.isPending) return <Skeleton className="h-16 w-full" />;
  if (stats.isError) {
    return (
      <p className="text-sm" role="alert">
        {t("loadFailed")}
      </p>
    );
  }
  const data = stats.data;
  if (data.pairs === 0) return <p className="text-muted-foreground text-sm">{t("none")}</p>;
  const level = agreementLevel(data.overall);
  const number = (value: number | null) => (value === null ? "–" : value.toFixed(2));
  return (
    <div className="grid gap-2 text-sm">
      <p>
        <Badge tone={level === "strong" ? "success" : level === "weak" ? "warning" : "neutral"}>
          {t(`levels.${level}`)}
        </Badge>{" "}
        {t("counts", { pairs: data.pairs, reviewers: data.reviewers, questions: data.questions })}
      </p>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-5">
        {(
          [
            ["kappa", number(data.overall.weighted_kappa)],
            ["spearman", number(data.overall.spearman)],
            ["gap", number(data.overall.mean_abs_diff)],
            [
              "withinOne",
              data.overall.within_one === null
                ? "–"
                : `${Math.round(data.overall.within_one * 100)}%`,
            ],
            [
              "bias",
              data.bias === null ? "–" : `${data.bias > 0 ? "+" : ""}${data.bias.toFixed(2)}`,
            ],
          ] as const
        ).map(([key, value]) => (
          <div key={key}>
            <dt className="text-muted-foreground text-xs">{t(key)}</dt>
            <dd className="tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
