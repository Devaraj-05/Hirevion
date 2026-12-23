"use client";

import { Badge, Button, Label, NativeSelect, Skeleton, toast } from "@hirevion/ui";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  type DeliveryStatus,
  listDeliveries,
  sendAgain,
  type WebhookDelivery,
  webhookKeys,
} from "@/admin/webhooks/api";
import { QueryFailed } from "@/data/query-failed";
import { eventKey } from "./webhook-sheet";

const TONES = { waiting: "neutral", delivered: "success", failed: "danger" } as const;

/** What came of one event, in a sentence: the receiver's answer, or what went wrong. */
export function useOutcome() {
  const t = useTranslations("admin.webhooks");
  const format = useFormatter();
  return (one: WebhookDelivery, enabled = true): string => {
    const parts: string[] = [];
    if (one.problem) parts.push(t(`problems.${one.problem}`, { status: one.response_status ?? 0 }));
    else if (one.status === "delivered")
      parts.push(t("answered", { status: one.response_status ?? 0, ms: one.took_ms ?? 0 }));
    if (one.status === "waiting" && one.next_attempt_at)
      parts.push(
        !enabled
          ? t("waitsForYou")
          : one.attempts === 0
            ? t("onItsWay")
            : t("nextTry", {
                count: one.attempts,
                when: format.dateTime(new Date(one.next_attempt_at), {
                  dateStyle: "medium",
                  timeStyle: "medium",
                }),
              }),
      );
    else if (one.status === "failed" && one.attempts > 1)
      parts.push(t("gaveUp", { count: one.attempts }));
    return parts.join(" ");
  };
}

/** The last 30 days of one address, read when someone opens it. */
export function WebhookLog({ id, enabled }: { id: string; enabled: boolean }) {
  const t = useTranslations("admin.webhooks");
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<DeliveryStatus | null>(null);
  const field = useId();
  const log = useInfiniteQuery({
    queryKey: webhookKeys.log(id, status),
    queryFn: ({ pageParam }) => listDeliveries(id, status, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    enabled: open,
  });
  const rows = log.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-accent">{t("log")}</summary>
      <div className="mt-3 grid grid-cols-[minmax(0,1fr)] gap-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor={field}>{t("show")}</Label>
            <NativeSelect
              id={field}
              value={status ?? ""}
              options={[
                { value: "", label: t("everything") },
                ...(["failed", "waiting", "delivered"] as const).map((one) => ({
                  value: one,
                  label: t(`states.${one}`),
                })),
              ]}
              onChange={(event) => setStatus((event.target.value || null) as DeliveryStatus | null)}
            />
          </div>
          <Button
            size="sm"
            variant="secondary"
            disabled={log.isFetching}
            onClick={() => void log.refetch()}
          >
            {t("refresh")}
          </Button>
        </div>
        {log.isError ? (
          <QueryFailed onRetry={() => void log.refetch()} />
        ) : !log.data ? (
          <Skeleton className="h-16 w-full" />
        ) : rows.length === 0 ? (
          <p className="text-muted-foreground">{t(status ? "noneSuch" : "nothingSent")}</p>
        ) : (
          <ul className="divide-y divide-separator">
            {rows.map((one) => (
              <Sent key={one.id} webhookId={id} one={one} enabled={enabled} />
            ))}
          </ul>
        )}
        {log.hasNextPage ? (
          <Button
            size="sm"
            variant="secondary"
            className="justify-self-start"
            disabled={log.isFetchingNextPage}
            onClick={() => void log.fetchNextPage()}
          >
            {t("more")}
          </Button>
        ) : null}
        <p className="text-muted-foreground text-xs">{t("logHint")}</p>
      </div>
    </details>
  );
}

function Sent({
  webhookId,
  one,
  enabled,
}: {
  webhookId: string;
  one: WebhookDelivery;
  enabled: boolean;
}) {
  const t = useTranslations("admin.webhooks");
  const format = useFormatter();
  const problems = useAdminProblem();
  const outcome = useOutcome();
  const queryClient = useQueryClient();
  const test = one.event === "webhook.test";
  const when = format.dateTime(new Date(one.created_at), {
    dateStyle: "medium",
    timeStyle: "medium",
  });
  const again = useMutation({
    mutationFn: () => sendAgain(webhookId, one.id),
    onSuccess: () => {
      toast.success(t("sendingAgain"), {});
      void queryClient.invalidateQueries({ queryKey: webhookKeys.deliveries(webhookId) });
    },
    onError: problems.show,
  });
  return (
    <li className="grid grid-cols-[minmax(0,1fr)] gap-1.5 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="grid min-w-0 gap-1">
          <span className="flex flex-wrap items-center gap-2">
            {t(`eventNames.${eventKey(one.event)}`)}
            <Badge tone={TONES[one.status]}>{t(`states.${one.status}`)}</Badge>
          </span>
          <span className="text-muted-foreground text-xs">
            {when}
            {one.sent_again ? ` · ${t("sentAgain")}` : null}
          </span>
          <span className="text-muted-foreground">{outcome(one, enabled)}</span>
        </div>
        {test || !enabled ? null : (
          <Button
            size="sm"
            variant="secondary"
            disabled={again.isPending}
            aria-label={t("againOf", { event: t(`eventNames.${eventKey(one.event)}`), when })}
            onClick={() => again.mutate()}
          >
            {one.status === "waiting" ? t("tryNow") : t("again")}
          </Button>
        )}
      </div>
      <details>
        <summary className="cursor-pointer text-muted-foreground text-xs">{t("content")}</summary>
        <p className="mt-2 break-all font-mono text-muted-foreground text-xs">
          {`webhook-id: ${one.event_id}`}
        </p>
        {/* Scrolls by itself on a narrow screen, so it must take the keyboard too. */}
        {/* biome-ignore lint/a11y/noNoninteractiveTabindex: a scrolling region is reached by keyboard */}
        <pre tabIndex={0} className="mt-2 overflow-x-auto rounded-md bg-surface-sunken p-3 text-xs">
          {JSON.stringify(one.payload, null, 2)}
        </pre>
      </details>
    </li>
  );
}
