"use client";

import { Badge, type BadgeTone } from "@hirevion/ui";
import { useFormatter, useTranslations } from "next-intl";
import type { BatchDetail, MessageItem, MessageStatus } from "./api";

const TONES: Record<MessageStatus, BadgeTone> = {
  scheduled: "info",
  waiting: "neutral",
  sent: "success",
  delivered: "success",
  bounced: "danger",
  failed: "danger",
  skipped: "warning",
  cancelled: "neutral",
};
/** The order the counts of a send are read in: what needs a look first. */
export const STATUS_ORDER = [
  "bounced",
  "failed",
  "waiting",
  "scheduled",
  "delivered",
  "sent",
  "skipped",
  "cancelled",
] as const satisfies readonly MessageStatus[];

export function StatusBadge({ status }: { status: MessageStatus }) {
  const t = useTranslations("emails.statuses");
  return <Badge tone={TONES[status]}>{t(status)}</Badge>;
}

/** Whether anything about a send can still change by itself soon. */
export const settling = (counts: BatchDetail["counts"]) => (counts.waiting ?? 0) > 0;

/** How many emails of a send are in each state, in words with colour. */
export function StatusCounts({ counts }: { counts: BatchDetail["counts"] }) {
  const t = useTranslations("emails.counts");
  return (
    <ul className="flex flex-wrap gap-1.5">
      {STATUS_ORDER.filter((status) => (counts[status] ?? 0) > 0).map((status) => (
        <li key={status}>
          <Badge tone={TONES[status]}>{t(status, { count: counts[status] ?? 0 })}</Badge>
        </li>
      ))}
    </ul>
  );
}

/** What is known about one email beyond its state: why it wasn't sent, when it goes, what the
 * mail server said. */
export function useOutcome() {
  const t = useTranslations("emails.outcome");
  const format = useFormatter();
  return (item: Pick<MessageItem, "status" | "reason" | "detail" | "send_at">): string | null => {
    if (item.reason) return t(`why.${item.reason}`);
    if (item.status === "scheduled" && item.send_at) {
      return t("goesAt", {
        time: format.dateTime(new Date(item.send_at), { dateStyle: "medium", timeStyle: "short" }),
      });
    }
    if (item.status === "bounced" || item.status === "failed" || item.status === "waiting") {
      return item.detail ? t("said", { detail: item.detail }) : null;
    }
    return null;
  };
}

/** Everybody a send was for, with what became of their email. */
export function PeopleList({ items }: { items: readonly MessageItem[] }) {
  const t = useTranslations("emails.people");
  const outcome = useOutcome();
  return (
    <ul
      aria-label={t("label")}
      className="max-h-[45dvh] divide-y divide-separator overflow-y-auto rounded-xl border border-border"
    >
      {items.map((item) => {
        const more = outcome(item);
        return (
          <li key={item.id} className="grid gap-1 px-4 py-2.5 text-sm">
            <div className="flex items-start justify-between gap-3">
              <span className="grid min-w-0">
                <span className="truncate font-medium">{item.name}</span>
                <span className="truncate text-muted-foreground text-xs">
                  {item.email ?? t("noAddress")}
                </span>
              </span>
              <StatusBadge status={item.status} />
            </div>
            {more ? <p className="break-words text-muted-foreground text-xs">{more}</p> : null}
          </li>
        );
      })}
    </ul>
  );
}
