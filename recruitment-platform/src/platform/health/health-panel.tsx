"use client";

import {
  Badge,
  type BadgeTone,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Skeleton,
} from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { QueryFailed } from "@/data/query-failed";
import { getHealth, getSecurity, type Health } from "./api";

type HealthState = Health["state"];

const TONES: Record<HealthState, BadgeTone> = {
  ok: "success",
  degraded: "warning",
  down: "danger",
};
const KNOWN_CHECKS = [
  "database",
  "valkey",
  "storage",
  "outbox",
  "ai",
  "dead_letters",
  "streams",
  "ai_prices",
  "backups",
] as const;
const REFRESH_MS = 30_000;

/** Platform → Health (D5-4c SP-22; ADR-0061): each service's state now, refreshed every 30 s;
 * every state is a word as well as a colour. */
export function HealthPanel() {
  const t = useTranslations("platform.health");
  const format = useFormatter();
  const health = useQuery({
    queryKey: ["platform", "health"],
    queryFn: getHealth,
    refetchInterval: REFRESH_MS,
  });
  if (health.isError) return <QueryFailed onRetry={() => void health.refetch()} />;
  if (!health.data) return <Skeleton className="h-64 w-full" />;
  const { data } = health;
  const checkName = (name: string) =>
    (KNOWN_CHECKS as readonly string[]).includes(name)
      ? t(`checks.${name as (typeof KNOWN_CHECKS)[number]}`)
      : name;
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center gap-3">
        <p role="status" className="flex items-center gap-2 text-sm">
          <Badge tone={TONES[data.state]}>{t(`states.${data.state}`)}</Badge>
          {t("checkedAt", {
            time: format.dateTime(new Date(data.checked_at), { timeStyle: "medium" }),
          })}
        </p>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void health.refetch()}
          disabled={health.isFetching}
        >
          {t("refresh")}
        </Button>
      </div>
      <Card className="max-w-4xl">
        <CardHeader>
          <CardTitle>{t("servicesTitle")}</CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="grid gap-3">
            {data.checks.map((check) => (
              <li
                key={check.name}
                className="flex flex-wrap items-baseline justify-between gap-2 border-border/60 border-b pb-2 text-sm last:border-0"
              >
                <span className="font-medium">{checkName(check.name)}</span>
                <span className="flex flex-wrap items-center gap-2 text-muted-foreground">
                  {check.detail}
                  {check.latency_ms === null || check.latency_ms === undefined
                    ? null
                    : ` · ${t("ms", { value: check.latency_ms })}`}
                  <Badge tone={TONES[check.state]}>{t(`states.${check.state}`)}</Badge>
                </span>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
      <div className="grid max-w-4xl gap-6 md:grid-cols-2">
        <StreamCard title={t("streamsTitle")} streams={data.streams} empty={t("noStreams")} />
        <StreamCard title={t("deadTitle")} streams={data.dead_letters} empty={t("noDead")} />
      </div>
      <p className="text-muted-foreground text-sm">
        {t("organizations", {
          active: data.organizations.active ?? 0,
          suspended: data.organizations.suspended ?? 0,
        })}
      </p>
    </div>
  );
}

function StreamCard({
  title,
  streams,
  empty,
}: {
  title: string;
  streams: Health["streams"];
  empty: string;
}) {
  const format = useFormatter();
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {streams.length === 0 ? (
          <p className="text-muted-foreground text-sm">{empty}</p>
        ) : (
          <dl className="grid gap-1.5 text-sm">
            {streams.map((stream) => (
              <div key={stream.name} className="flex justify-between gap-3">
                <dt className="truncate font-mono text-xs">{stream.name}</dt>
                <dd className="tabular-nums">{format.number(stream.length)}</dd>
              </div>
            ))}
          </dl>
        )}
      </CardContent>
    </Card>
  );
}

/** Platform → Security (D5-4c SP-22; ADR-0061): what this deployment enforces, read-only. */
export function SecurityPanel() {
  const t = useTranslations("platform.security");
  const groups = useQuery({ queryKey: ["platform", "security"], queryFn: getSecurity });
  if (groups.isError) return <QueryFailed onRetry={() => void groups.refetch()} />;
  if (!groups.data) return <Skeleton className="h-64 w-full" />;
  const label = (key: string) =>
    t.has(`labels.${key}` as "labels.idle_minutes")
      ? t(`labels.${key}` as "labels.idle_minutes")
      : key;
  return (
    <div className="grid gap-6">
      <p className="max-w-3xl text-muted-foreground text-sm">{t("lead")}</p>
      <div className="grid max-w-4xl gap-6 md:grid-cols-2">
        {groups.data.map((group) => (
          <Card key={group.key}>
            <CardHeader>
              <CardTitle>{label(group.key)}</CardTitle>
            </CardHeader>
            <CardContent>
              <dl className="grid gap-1.5 text-sm">
                {group.settings.map((setting) => (
                  <div key={setting.key} className="flex justify-between gap-3">
                    <dt className="text-muted-foreground">{label(setting.key)}</dt>
                    <dd className="tabular-nums">{setting.value}</dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
