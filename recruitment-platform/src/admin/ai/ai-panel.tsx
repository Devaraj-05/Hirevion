"use client";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Skeleton,
  TableScroll,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import { type AiConfiguration, aiKeys, getAiPage, getUsage, saveAlertPercent } from "./api";
import { VectorsCard } from "./vectors-card";

const VECTORS_POLL_MS = 10_000;
const TIERS = ["fast", "strong", "vision"] as const;

/** What the AI calls run on, by name: the profile, each route's provider and models (vision and
 * page reading go with screening), and the one provider every stored vector comes from. */
export function RoutesCard({ configuration }: { configuration: AiConfiguration }) {
  const t = useTranslations("admin.ai");
  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle>{t("routesTitle")}</CardTitle>
        <p className="text-muted-foreground text-sm">
          {t("routesLead", { profile: configuration.profile })}
        </p>
      </CardHeader>
      <CardContent className="grid gap-4 sm:grid-cols-2">
        {Object.entries(configuration.routes).map(([route, models]) => (
          <dl key={route} className="grid gap-1.5 rounded-xl border border-border/70 p-3 text-sm">
            <dt className="font-semibold">
              {t(`routes.${route as "screening"}`)} <Badge tone="neutral">{models.provider}</Badge>
            </dt>
            {TIERS.filter((tier) => models[tier] !== undefined).map((tier) => (
              <dd key={tier} className="flex justify-between gap-3">
                <span className="text-muted-foreground">{t(`tiers.${tier}`)}</span>
                <span className="truncate font-mono text-xs">{models[tier]}</span>
              </dd>
            ))}
          </dl>
        ))}
        <p className="text-muted-foreground text-xs sm:col-span-2">
          {t("embedding", {
            provider: configuration.embedding.provider ?? "",
            model: configuration.embedding.model ?? "",
          })}
        </p>
        <p className="text-muted-foreground text-xs sm:col-span-2">
          {t("speech", {
            stt: configuration.speech.stt ?? "",
            tts: configuration.speech.tts ?? "",
          })}
        </p>
      </CardContent>
    </Card>
  );
}

/** Settings > AI and usage (D5-3 SP-22): what runs, what was used, and the monthly budget. */
export function AiPanel() {
  const t = useTranslations("admin.ai");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const page = useQuery({
    queryKey: aiKeys.page,
    queryFn: ({ client, queryKey }) => getAiPage(client.getQueryData(queryKey) !== undefined),
    // While the vectors are made again, their progress moves.
    refetchInterval: (query) =>
      query.state.data?.vectors.status === "rebuilding" ? VECTORS_POLL_MS : false,
  });
  // Seeded once, so a refetch (the window regaining focus) never clears what is being typed.
  const [percent, setPercent] = useState<string | null>(null);
  useEffect(() => {
    if (page.data && percent === null) setPercent(String(page.data.budget.alert_percent));
  }, [page.data, percent]);
  const save = useMutation({
    mutationFn: (value: number) => saveAlertPercent(value),
    onSuccess: () => {
      toast.success(t("saved"), {});
      void queryClient.invalidateQueries({ queryKey: aiKeys.page });
    },
    onError: problems.show,
  });
  if (page.isError) return <QueryFailed onRetry={() => void page.refetch()} />;
  if (!page.data) return <Skeleton className="h-64 w-full" />;
  const { budget, configuration, purposes, vectors } = page.data;
  const money = (value: number) =>
    format.number(value, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
  const share = budget.budget_usd > 0 ? Math.min(1, budget.spent_usd / budget.budget_usd) : 1;
  const value = Number(percent);
  const valid = Number.isInteger(value) && value >= 1 && value <= 100;
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <Card className="max-w-4xl">
        <CardHeader>
          <CardTitle>{t("budgetTitle")}</CardTitle>
          <p className="text-muted-foreground text-sm">
            {budget.set_by_platform ? t("budgetByPlatform") : t("budgetDefault")}
          </p>
        </CardHeader>
        <CardContent className="grid gap-4">
          <div className="grid gap-2">
            <div className="flex items-baseline justify-between text-sm">
              <span>
                {t("spent", { spent: money(budget.spent_usd), budget: money(budget.budget_usd) })}
              </span>
              {budget.spent_up ? (
                <Badge tone="danger">{t("spentUp")}</Badge>
              ) : budget.alert ? (
                <Badge tone="warning">{t("alert")}</Badge>
              ) : null}
            </div>
            <div
              role="img"
              aria-label={t("meterLabel", { percent: Math.round(share * 100) })}
              className="h-2 rounded-full bg-surface-sunken"
            >
              <div
                className={`h-2 rounded-full ${
                  budget.spent_up ? "bg-danger" : budget.alert ? "bg-warning" : "bg-chart-1"
                }`}
                style={{ width: `${Math.max(1, share * 100)}%` }}
              />
            </div>
            <p className="text-muted-foreground text-sm">
              {budget.spent_up ? t("spentUpHint") : t("counts")}{" "}
              {budget.estimated_usd > 0
                ? t("ofWhichEstimated", { amount: money(budget.estimated_usd) })
                : null}
            </p>
            {budget.unpriced_calls > 0 ? (
              <p className="text-danger text-sm">
                {t("unpricedCalls", {
                  count: budget.unpriced_calls,
                  amount: money(budget.assumed_usd),
                })}
              </p>
            ) : null}
            {budget.without_price.length > 0 ? (
              <p className="text-danger text-sm">
                {t("withoutPrice", { models: budget.without_price.join(", ") })}
              </p>
            ) : null}
          </div>
          <form
            method="post"
            className="flex flex-wrap items-end gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              if (valid) save.mutate(value);
            }}
          >
            <div className="grid gap-1">
              <Label htmlFor={`${id}-percent`}>{t("alertAt")}</Label>
              <Input
                id={`${id}-percent`}
                type="text"
                inputMode="numeric"
                value={percent ?? ""}
                aria-invalid={!valid}
                onChange={(event) => setPercent(event.target.value)}
                className="w-24"
              />
            </div>
            <Button type="submit" disabled={!valid || save.isPending}>
              {t("save")}
            </Button>
          </form>
        </CardContent>
      </Card>
      <RoutesCard configuration={configuration} />
      <VectorsCard vectors={vectors} />
      <Card className="max-w-4xl">
        <CardHeader>
          <CardTitle>{t("purposesTitle")}</CardTitle>
          <p className="text-muted-foreground text-sm">
            {t("purposesLead", { days: page.data.window_days })}
          </p>
        </CardHeader>
        <CardContent>
          {purposes.length === 0 ? (
            <p className="text-muted-foreground text-sm">{t("noCalls")}</p>
          ) : (
            <TableScroll label={t("purposesTitle")}>
              <table className="w-full text-sm">
                <caption className="sr-only">{t("purposesTitle")}</caption>
                <thead>
                  <tr className="text-left text-muted-foreground">
                    {(["purpose", "calls", "failures", "p95", "cost", "versions"] as const).map(
                      (column) => (
                        <th key={column} scope="col" className="py-2 pr-3 font-medium">
                          {t(`columns.${column}`)}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {purposes.map((row) => (
                    <tr key={row.purpose} className="border-border/60 border-t align-top">
                      <th scope="row" className="py-2 pr-3 text-left font-mono font-normal text-xs">
                        {row.purpose}
                      </th>
                      <td className="py-2 pr-3 tabular-nums">{format.number(row.calls)}</td>
                      <td className="py-2 pr-3 tabular-nums">{format.number(row.failures)}</td>
                      <td className="py-2 pr-3 tabular-nums">
                        {row.p95_latency_ms === null
                          ? "—"
                          : t("ms", { value: format.number(row.p95_latency_ms) })}
                      </td>
                      <td className="py-2 pr-3 tabular-nums">
                        {money(row.cost_usd)}
                        {row.unpriced_calls > 0 ? (
                          <span className="block text-danger text-xs">
                            {t("rowUnpriced", { count: row.unpriced_calls })}
                          </span>
                        ) : row.estimated_calls > 0 ? (
                          <span className="block text-muted-foreground text-xs">
                            {t("rowEstimated")}
                          </span>
                        ) : null}
                      </td>
                      <td className="py-2 font-mono text-xs">
                        {[...row.models, ...row.prompt_versions].join(", ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableScroll>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/** Message keys can't hold dots, so `storage.bytes` is `meters.storage_bytes`. */
export function meterKey(meter: string) {
  return `meters.${meter.replaceAll(".", "_")}` as "meters.storage_bytes";
}

/** Settings > AI and usage (D5-3 SP-22): each meter this month and last, against quotas. */
export function UsagePanel() {
  const t = useTranslations("admin.usage");
  const format = useFormatter();
  const usage = useQuery({ queryKey: aiKeys.usage, queryFn: getUsage });
  if (usage.isError) return <QueryFailed onRetry={() => void usage.refetch()} />;
  if (!usage.data) return <Skeleton className="h-48 w-full" />;
  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <p className="text-muted-foreground text-sm">{t("lead")}</p>
      </CardHeader>
      <CardContent>
        {usage.data.meters.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("empty")}</p>
        ) : (
          <ul className="grid gap-4">
            {usage.data.meters.map((meter) => (
              <li key={meter.meter} className="grid gap-1.5">
                <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
                  <span className="font-medium">
                    {t.has(meterKey(meter.meter)) ? t(meterKey(meter.meter)) : meter.meter}
                  </span>
                  <span className="text-muted-foreground tabular-nums">
                    {meter.limit === null || meter.limit === undefined
                      ? t("noLimit", { used: format.number(meter.this_month) })
                      : t("ofLimit", {
                          used: format.number(meter.this_month),
                          limit: format.number(meter.limit),
                        })}
                  </span>
                </div>
                {meter.used_percent === null || meter.used_percent === undefined ? null : (
                  <div
                    role="img"
                    aria-label={t("meterLabel", { percent: meter.used_percent })}
                    className="h-2 rounded-full bg-surface-sunken"
                  >
                    <div
                      className="h-2 rounded-full bg-chart-1"
                      style={{ width: `${Math.max(1, Math.min(100, meter.used_percent))}%` }}
                    />
                  </div>
                )}
                <span className="text-muted-foreground text-xs">
                  {t("lastMonth", { used: format.number(meter.last_month) })}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
