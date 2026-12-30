"use client";

import { cn } from "@hirevion/ui";
import Link from "next/link";
import { useFormatter, useNow, useTranslations } from "next-intl";
import type { ReactNode } from "react";
import type { Notification } from "./api";
import { useSentence } from "./use-notifications";

/** One notification: what happened, where and when, as a link to it. Following it reads it. */
export function NotificationLine({
  one,
  onFollow,
  children,
}: {
  one: Notification;
  onFollow: () => void;
  /** What else can be done with it. */
  children?: ReactNode;
}) {
  const t = useTranslations("notifications");
  const format = useFormatter();
  const now = useNow({ updateInterval: 60_000 });
  const sentence = useSentence();
  const about = [one.job_title, one.interview_reference].filter(Boolean).join(" · ");
  return (
    <li className="flex items-start gap-3 px-4 py-3">
      <span
        aria-hidden
        className={cn("mt-1.5 size-2 shrink-0 rounded-full", one.read ? "" : "bg-accent")}
      />
      <Link
        href={one.link}
        onClick={onFollow}
        className="grid min-w-0 flex-1 gap-0.5 rounded-md text-sm hover:underline"
      >
        <span className={cn("break-words", one.read ? "" : "font-medium")}>
          {one.read ? null : <span className="sr-only">{`${t("isUnread")}: `}</span>}
          {sentence(one)}
        </span>
        <span className="break-words text-muted-foreground text-xs">
          {about ? `${about} · ` : null}
          <time dateTime={one.last_at}>{format.relativeTime(new Date(one.last_at), now)}</time>
        </span>
      </Link>
      {children}
    </li>
  );
}
