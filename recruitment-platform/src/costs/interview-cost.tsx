"use client";

import {
  Badge,
  type BadgeTone,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Skeleton,
  TableScroll,
} from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { QueryFailed } from "@/data/query-failed";
import { costKeys, getInterviewCost, type InterviewCostView } from "./api";
import { useMoney, useRateNote } from "./money";

const TONES: Record<InterviewCostView["parts"][number]["basis"], BadgeTone> = {
  priced: "neutral",
  estimated: "warning",
  unpriced: "danger",
};

/** What this interview has cost (audit Q161, ADR-0138), for administrators: each part's measured
 * use, its amount, and whether the price behind it is the vendor's own. */
export function InterviewCost({ interviewId }: { interviewId: string }) {
  const t = useTranslations("costs");
  const cost = useQuery({
    queryKey: costKeys.interview(interviewId),
    queryFn: () => getInterviewCost(interviewId),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("interview.title")}</CardTitle>
        <p className="text-muted-foreground text-sm">{t("interview.lead")}</p>
      </CardHeader>
      <CardContent>
        {cost.isError ? (
          <QueryFailed onRetry={() => void cost.refetch()} />
        ) : !cost.data ? (
          <Skeleton className="h-32 w-full" />
        ) : cost.data.parts.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("interview.none")}</p>
        ) : (
          <InterviewCostTable cost={cost.data} />
        )}
      </CardContent>
    </Card>
  );
}

function InterviewCostTable({ cost }: { cost: InterviewCostView }) {
  const t = useTranslations("costs");
  const format = useFormatter();
  const money = useMoney(cost.currency);
  const rate = useRateNote(cost.currency);
  return (
    <div className="grid gap-4">
      <p className="text-sm">
        <span className="font-semibold text-lg tabular-nums">{money(cost.amount)}</span>{" "}
        {cost.estimated_amount > 0 ? (
          <span className="text-muted-foreground">
            {t("ofWhichEstimated", { amount: money(cost.estimated_amount) })}
          </span>
        ) : null}
      </p>
      {cost.unpriced_calls > 0 ? (
        <p className="text-danger text-sm">{t("unpriced", { count: cost.unpriced_calls })}</p>
      ) : null}
      <TableScroll label={t("interview.title")}>
        <table className="w-full text-sm">
          <caption className="sr-only">{t("interview.title")}</caption>
          <thead>
            <tr className="text-left text-muted-foreground">
              <th scope="col" className="py-2 pr-3 font-medium">
                {t("columns.part")}
              </th>
              <th scope="col" className="py-2 pr-3 font-medium">
                {t("columns.used")}
              </th>
              <th scope="col" className="py-2 pr-3 font-medium">
                {t("columns.price")}
              </th>
              <th scope="col" className="py-2 text-right font-medium">
                {t("columns.cost")}
              </th>
            </tr>
          </thead>
          <tbody>
            {cost.parts.map((part) => (
              <tr key={part.part} className="border-border/60 border-t">
                <th scope="row" className="py-2 pr-3 text-left font-medium">
                  {t(`parts.${part.part}`)}
                </th>
                <td className="py-2 pr-3 tabular-nums">
                  {t(`units.${part.unit}`, {
                    amount: format.number(part.quantity, {
                      maximumFractionDigits: part.unit === "gb_months" ? 3 : 1,
                    }),
                  })}
                </td>
                <td className="py-2 pr-3">
                  <Badge tone={TONES[part.basis]}>{t(`basis.${part.basis}`)}</Badge>
                </td>
                <td className="py-2 text-right tabular-nums">{money(part.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <p className="max-w-[75ch] text-muted-foreground text-xs">
        {t("interview.how", { version: cost.price_version })} {rate}
      </p>
    </div>
  );
}
