"use client";

import { Card, CardContent, CardHeader, CardTitle, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { RoutesCard } from "@/admin/ai/ai-panel";
import { aiKeys, getPlatformAi } from "@/admin/ai/api";

/** Platform → AI (D5-3 SP-22): what every organisation's AI calls run on (set per deployment,
 * ADR-0034), the screening fallback and the default monthly budget. Names only, never keys. */
export function PlatformAiPanel() {
  const t = useTranslations("platform.ai");
  const format = useFormatter();
  const configuration = useQuery({ queryKey: aiKeys.platform, queryFn: getPlatformAi });
  if (!configuration.data) return <Skeleton className="h-64 w-full" />;
  return (
    <div className="grid gap-6">
      <RoutesCard configuration={configuration.data} />
      <Card className="max-w-4xl">
        <CardHeader>
          <CardTitle>{t("defaultsTitle")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-2 text-sm">
          <p>{t("fallback", { fallback: configuration.data.screening_fallback })}</p>
          <p>
            {t("budget", {
              budget: format.number(configuration.data.default_monthly_budget_usd, {
                style: "currency",
                currency: "USD",
              }),
            })}
          </p>
          <p className="text-muted-foreground text-xs">{t("deployment")}</p>
        </CardContent>
      </Card>
    </div>
  );
}
