"use client";

import { Badge, type BadgeTone } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useId } from "react";
import { type CandidateText, getCandidateTexts, messageKeys } from "./api";

const TONES: Record<CandidateText["status"], BadgeTone> = {
  waiting: "neutral",
  sending: "neutral",
  sent: "neutral",
  delivered: "success",
  read: "success",
  failed: "danger",
  skipped: "warning",
};
const POLL_MS = 5_000;

/** The texts to one candidate about the job, beside their emails (ADR-0153). Nothing shows when
 * there are none and the candidate didn't agree to any: most organisations send none. */
export function CandidateTexts({ applicationId }: { applicationId: string }) {
  const t = useTranslations("emails.texts");
  const format = useFormatter();
  const id = useId();
  const texts = useQuery({
    queryKey: messageKeys.texts(applicationId),
    queryFn: () => getCandidateTexts(applicationId),
    refetchInterval: (query) =>
      query.state.data?.items.some((item) => ["waiting", "sending"].includes(item.status))
        ? POLL_MS
        : false,
  });
  const data = texts.data;
  if (!data || (data.items.length === 0 && data.agreed.length === 0)) return null;
  const moment = (value: string) =>
    format.dateTime(new Date(value), { dateStyle: "medium", timeStyle: "short" });
  return (
    <section aria-labelledby={id} className="grid gap-2.5 text-sm">
      <h3 id={id} className="font-semibold text-[0.9375rem]">
        {t("title")}
      </h3>
      <p className="text-muted-foreground text-xs">
        {data.agreed.length > 0
          ? t("agreed", {
              channels: format.list(data.agreed.map((channel) => t(`channels.${channel}`))),
            })
          : t("stopped")}
      </p>
      {data.items.length > 0 ? (
        <ul className="surface-card divide-y divide-separator">
          {data.items.map((item) => (
            <li key={item.id} className="grid gap-1 px-4 py-3">
              <div className="flex items-start justify-between gap-3">
                <span className="min-w-0 break-words">{item.text}</span>
                <Badge tone={TONES[item.status]}>{t(`status.${item.status}`)}</Badge>
              </div>
              <p className="text-muted-foreground text-xs">
                {t("to", {
                  channel: t(`channels.${item.channel}`),
                  number: item.number,
                  when: moment(item.sent_at ?? item.created_at),
                })}
              </p>
              {item.status === "waiting" && new Date(item.due_at) > new Date(item.created_at) ? (
                <p className="text-xs">{t("waitsUntil", { when: moment(item.due_at) })}</p>
              ) : null}
              {item.reason ? (
                <p className="break-words text-xs">
                  {t(`reasons.${item.reason}`)}
                  {item.detail ? ` (${item.detail})` : null}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
