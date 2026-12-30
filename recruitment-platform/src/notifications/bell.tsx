"use client";

import {
  Button,
  IconButton,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Skeleton,
} from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { countUnread, listNotifications, notificationKeys } from "./api";
import { NotificationLine } from "./notification-line";
import { useNotificationChanges } from "./use-notifications";

const ASK_AGAIN_MS = 30_000;
const LATEST = 7;
/** The API counts no further. */
const MANY = 100;

/** The bell on every page: how many notifications are unread, and the latest of them. */
export function NotificationBell() {
  const t = useTranslations("notifications");
  const format = useFormatter();
  const [open, setOpen] = useState(false);
  const { mark, readAll } = useNotificationChanges();
  const unread = useQuery({
    queryKey: notificationKeys.unread,
    queryFn: countUnread,
    refetchInterval: ASK_AGAIN_MS,
  });
  const count = unread.data ?? 0;
  const latest = useQuery({
    // The count is part of it: when something new comes, an open list shows it.
    queryKey: [...notificationKeys.latest, count],
    queryFn: () => listNotifications({ unread: false, kind: null }, null, LATEST),
    enabled: open,
  });
  const items = latest.data?.items ?? [];
  const newest = items[0]?.last_at;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <IconButton
          label={count >= MANY ? t("bellMany") : t("bell", { count })}
          icon={
            <span className="relative">
              <Bell aria-hidden />
              {count > 0 ? (
                <span
                  aria-hidden
                  className="absolute -top-2 -right-2.5 min-w-4 rounded-full bg-accent px-1 text-center font-semibold text-[0.625rem] text-accent-foreground leading-4 tabular-nums"
                >
                  {count >= MANY ? t("many") : format.number(count)}
                </span>
              ) : null}
            </span>
          }
        />
      </PopoverTrigger>
      <PopoverContent
        align="start"
        aria-label={t("title")}
        className="w-[min(24rem,calc(100vw-2rem))] p-0"
      >
        <div className="flex items-center justify-between gap-2 border-separator border-b px-4 py-2">
          <p className="font-semibold text-sm">{t("title")}</p>
          {count > 0 && newest ? (
            <Button
              variant="ghost"
              size="sm"
              disabled={readAll.isPending}
              onClick={() => readAll.mutate({ until: newest, kind: null })}
            >
              {t("readAll")}
            </Button>
          ) : null}
        </div>
        {latest.isError ? (
          <div className="p-4">
            <QueryFailed onRetry={() => void latest.refetch()} />
          </div>
        ) : latest.isPending ? (
          <Skeleton className="m-4 h-24" />
        ) : items.length === 0 ? (
          <p className="px-4 py-6 text-muted-foreground text-sm">{t("empty")}</p>
        ) : (
          <ul className="max-h-[60dvh] divide-y divide-separator overflow-y-auto">
            {items.map((one) => (
              <NotificationLine
                key={one.id}
                one={one}
                onFollow={() => {
                  setOpen(false);
                  if (!one.read) mark.mutate({ id: one.id, read: true });
                }}
              />
            ))}
          </ul>
        )}
        <div className="flex flex-wrap justify-between gap-2 border-separator border-t px-4 py-2.5 text-sm">
          <Link
            href="/notifications"
            onClick={() => setOpen(false)}
            className="font-medium text-accent hover:underline"
          >
            {t("all")}
          </Link>
          <Link
            href="/notifications/settings"
            onClick={() => setOpen(false)}
            className="text-muted-foreground hover:underline"
          >
            {t("settings")}
          </Link>
        </div>
      </PopoverContent>
    </Popover>
  );
}
