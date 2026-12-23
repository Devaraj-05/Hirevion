"use client";

import { Badge, Card, CardContent, CardHeader, CardTitle } from "@hirevion/ui";
import { useFormatter, useTranslations } from "next-intl";
import type { AiVectors } from "./api";

/** The vectors that say how close a resume is to a job: of which model they are and, when the
 * model has changed, how far making them again is and what it costs (ADR-0134). */
export function VectorsCard({ vectors }: { vectors: AiVectors }) {
  const t = useTranslations("admin.ai.vectors");
  const format = useFormatter();
  const money = (value: number) =>
    value > 0 && value < 0.01
      ? t("underACent")
      : format.number(value, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
  const going = vectors.status === "current" ? null : vectors.status;
  const share = vectors.total > 0 ? vectors.done / vectors.total : 0;
  const values = { model: vectors.model, done: vectors.done, total: vectors.total };
  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          {t("title")}
          {going ? (
            <Badge tone={going === "waiting" ? "warning" : "info"}>{t(`status.${going}`)}</Badge>
          ) : null}
        </CardTitle>
        <p className="text-muted-foreground text-sm">{t("lead")}</p>
      </CardHeader>
      <CardContent className="grid gap-2 text-sm">
        {going ? (
          <>
            <p>{t("changed", { model: vectors.model })}</p>
            <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <span>{t("progress", values)}</span>
              <span className="text-muted-foreground">
                {vectors.estimated_usd === null
                  ? t("cost", { cost: money(vectors.cost_usd) })
                  : t("costOf", {
                      cost: money(vectors.cost_usd),
                      estimate: money(vectors.estimated_usd),
                    })}
              </span>
            </div>
            <div
              role="img"
              aria-label={t("meterLabel", { percent: Math.round(share * 100) })}
              className="h-2 rounded-full bg-surface-sunken"
            >
              <div
                className={`h-2 rounded-full ${vectors.status === "waiting" ? "bg-warning" : "bg-chart-1"}`}
                style={{ width: `${Math.min(100, share * 100)}%` }}
              />
            </div>
            {vectors.reason ? <p role="status">{t(`reasons.${vectors.reason}`)}</p> : null}
          </>
        ) : (
          <p>
            {vectors.vectors === 0
              ? t("none", { model: vectors.model })
              : t("current", {
                  count: vectors.vectors - vectors.of_another_model,
                  model: vectors.model,
                })}
          </p>
        )}
        {!going && vectors.finished_at ? (
          <p className="text-muted-foreground">
            {t("finished", {
              count: vectors.done,
              when: format.dateTime(new Date(vectors.finished_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
              cost: money(vectors.cost_usd),
            })}
          </p>
        ) : null}
        {vectors.refused > 0 ? <p>{t("refused", { count: vectors.refused })}</p> : null}
      </CardContent>
    </Card>
  );
}
