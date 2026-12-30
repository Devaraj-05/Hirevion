"use client";

import { Skeleton, TableScroll } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { Section } from "@/analytics/section";
import { QueryFailed } from "@/data/query-failed";
import { COSTS_EXPORT, costKeys, getCosts, type InterviewCosts } from "./api";
import { useMoney, useRateNote } from "./money";

/** What an interview costs on average, per job and month (audit Q161, ADR-0138). */
export function CostAverages() {
  const t = useTranslations("costs");
  const costs = useQuery({ queryKey: costKeys.all, queryFn: getCosts });
  return (
    <Section title={t("averages.title")} lead={t("averages.lead")} query={null}>
      {costs.isError ? (
        <QueryFailed onRetry={() => void costs.refetch()} />
      ) : !costs.data ? (
        <Skeleton className="h-32 w-full" />
      ) : costs.data.rows.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("averages.none")}</p>
      ) : (
        <Averages costs={costs.data} />
      )}
    </Section>
  );
}

function Averages({ costs }: { costs: InterviewCosts }) {
  const t = useTranslations("costs");
  const format = useFormatter();
  const money = useMoney(costs.currency);
  const rate = useRateNote(costs.currency);
  const unpriced = costs.rows.reduce((sum, row) => sum + row.unpriced_calls, 0);
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-3 text-sm">
        <p>
          {t("averages.overall", {
            average: money(costs.average ?? 0),
            count: costs.interviews,
            months: costs.months,
          })}
        </p>
        <a
          href={COSTS_EXPORT}
          download
          className="inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 font-medium text-accent hover:bg-accent-subtle focus-visible:outline-2 focus-visible:outline-ring"
        >
          <Download aria-hidden className="size-4" />
          {t("averages.export")}
        </a>
      </div>
      {unpriced > 0 ? (
        <p className="text-danger text-sm">{t("unpriced", { count: unpriced })}</p>
      ) : null}
      <TableScroll label={t("averages.title")}>
        <table className="w-full text-sm">
          <caption className="sr-only">{t("averages.title")}</caption>
          <thead>
            <tr className="text-left text-muted-foreground">
              <th scope="col" className="py-2 pr-3 font-medium">
                {t("columns.month")}
              </th>
              <th scope="col" className="py-2 pr-3 font-medium">
                {t("columns.job")}
              </th>
              {(["interviews", "average", "total", "estimated"] as const).map((column) => (
                <th key={column} scope="col" className="py-2 pl-3 text-right font-medium">
                  {t(`columns.${column}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {costs.rows.map((row) => (
              <tr key={`${row.month} ${row.job_id}`} className="border-border/60 border-t">
                <td className="whitespace-nowrap py-2 pr-3">
                  {format.dateTime(new Date(`${row.month}-01T00:00:00Z`), {
                    month: "short",
                    year: "numeric",
                    timeZone: "UTC",
                  })}
                </td>
                <th scope="row" className="py-2 pr-3 text-left font-medium">
                  <Link href={`/jobs/${row.job_id}`} className="hover:underline">
                    {row.title}
                  </Link>
                </th>
                <td className="py-2 pl-3 text-right tabular-nums">
                  {format.number(row.interviews)}
                </td>
                <td className="py-2 pl-3 text-right tabular-nums">{money(row.average)}</td>
                <td className="py-2 pl-3 text-right tabular-nums">{money(row.total)}</td>
                <td className="py-2 pl-3 text-right tabular-nums">{money(row.estimated)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <p className="max-w-[75ch] text-muted-foreground text-xs">
        {t("averages.how")} {rate}
      </p>
    </div>
  );
}
