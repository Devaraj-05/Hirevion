"use client";

import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import { type CostCurrency, costKeys, getCosts, saveCurrency } from "./api";
import { useRateNote } from "./money";

/** The currency interviews' costs are shown in (ADR-0138). They are kept in US dollars; the rate
 * is the administrator's own, with its date, and both are shown beside the amounts. */
export function CostCurrencySettings() {
  const t = useTranslations("costs.currency");
  const costs = useQuery({ queryKey: costKeys.all, queryFn: getCosts });
  return (
    <Card className="max-w-4xl">
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <p className="text-muted-foreground text-sm">{t("lead")}</p>
      </CardHeader>
      <CardContent>
        {costs.isError ? (
          <QueryFailed onRetry={() => void costs.refetch()} />
        ) : !costs.data ? (
          <Skeleton className="h-16 w-full" />
        ) : (
          <CurrencyForm currency={costs.data.currency} />
        )}
      </CardContent>
    </Card>
  );
}

const today = () => new Date().toISOString().slice(0, 10);

function CurrencyForm({ currency }: { currency: CostCurrency }) {
  const t = useTranslations("costs.currency");
  const id = useId();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const note = useRateNote(currency);
  const [code, setCode] = useState(currency.code);
  const [rate, setRate] = useState(String(currency.usd_rate));
  const [date, setDate] = useState(currency.rate_date ?? today());
  const save = useMutation({
    mutationFn: saveCurrency,
    onSuccess: () => {
      toast.success(t("saved"), {});
      void queryClient.invalidateQueries({ queryKey: costKeys.all });
    },
    onError: problems.show,
  });
  const dollars = code.toUpperCase() === "USD";
  const goodCode = /^[A-Za-z]{3}$/.test(code);
  const goodRate = dollars || (/^\d+(\.\d+)?$/.test(rate) && Number(rate) > 0);
  const goodDate = /^\d{4}-\d\d-\d\d$/.test(date) && date <= today();
  return (
    <form
      method="post"
      className="grid gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (goodCode && goodRate && goodDate) {
          save.mutate({
            code: code.toUpperCase(),
            usd_rate: dollars ? "1" : rate,
            rate_date: date,
          });
        }
      }}
    >
      <div className="flex flex-wrap items-end gap-3">
        <div className="grid gap-1">
          <Label htmlFor={`${id}-code`}>{t("code")}</Label>
          <Input
            id={`${id}-code`}
            value={code}
            maxLength={3}
            autoCapitalize="characters"
            aria-invalid={!goodCode}
            onChange={(event) => setCode(event.target.value)}
            className="w-24 uppercase"
          />
        </div>
        <div className="grid gap-1">
          <Label htmlFor={`${id}-rate`}>{t("rateLabel")}</Label>
          <Input
            id={`${id}-rate`}
            inputMode="decimal"
            value={dollars ? "1" : rate}
            disabled={dollars}
            aria-invalid={!goodRate}
            onChange={(event) => setRate(event.target.value)}
            className="w-32"
          />
        </div>
        <div className="grid gap-1">
          <Label htmlFor={`${id}-date`}>{t("date")}</Label>
          <Input
            id={`${id}-date`}
            type="date"
            value={date}
            max={today()}
            aria-invalid={!goodDate}
            onChange={(event) => setDate(event.target.value)}
            className="w-44"
          />
        </div>
        <Button type="submit" disabled={!goodCode || !goodRate || !goodDate || save.isPending}>
          {t("save")}
        </Button>
      </div>
      <p className="text-muted-foreground text-xs">{note ?? t("dollars")}</p>
    </form>
  );
}
