"use client";

import { Button, EmptyState, IconButton, Label, NativeSelect, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { Bell, Check, RotateCcw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { Pager } from "@/data/pager";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { Segmented } from "@/ui/segmented";
import {
  getNotificationSettings,
  listNotifications,
  type NotificationKind,
  notificationKeys,
} from "./api";
import { NotificationLine } from "./notification-line";
import { useNotificationChanges, useSentence } from "./use-notifications";

const PAGE = 25;
const ASK_AGAIN_MS = 30_000;
const ANY = "";

/** Everything the reader was told lately. What they may no longer see isn't there. */
export function NotificationsPage() {
  const t = useTranslations("notifications");
  const id = useId();
  const sentence = useSentence();
  const [view, setView] = useState<"all" | "unread">("all");
  const [kind, setKind] = useState<NotificationKind | null>(null);
  const filter = { unread: view === "unread", kind };
  // Which kinds this person can be told of at all.
  const settings = useQuery({
    queryKey: notificationKeys.settings,
    queryFn: getNotificationSettings,
  });
  const list = useCursorPage(
    notificationKeys.list(filter),
    (cursor) => listNotifications(filter, cursor, PAGE),
    () => ASK_AGAIN_MS,
  );
  const { mark, readAll, remove } = useNotificationChanges();
  const newest = list.pageIndex === 0 ? list.rows[0]?.last_at : undefined;

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-4">
          <Segmented
            label={t("filter")}
            value={view}
            onChange={setView}
            options={[
              { value: "all", label: t("everything") },
              { value: "unread", label: t("unread") },
            ]}
          />
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-kind`}>{t("kind")}</Label>
            <NativeSelect
              id={`${id}-kind`}
              value={kind ?? ANY}
              onChange={(event) => setKind((event.target.value || null) as NotificationKind | null)}
              options={[
                { value: ANY, label: t("anyKind") },
                ...(settings.data?.choices ?? []).map((one) => ({
                  value: one.kind,
                  label: t(`kinds.${one.kind}`),
                })),
              ]}
            />
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            disabled={readAll.isPending || !newest || list.rows.every((one) => one.read)}
            onClick={() => newest && readAll.mutate({ until: newest, kind })}
          >
            {t("readAll")}
          </Button>
          <Button variant="secondary" asChild>
            <Link href="/notifications/settings">{t("settings")}</Link>
          </Button>
        </div>
      </div>
      {list.error ? (
        <QueryFailed onRetry={list.refetch} />
      ) : list.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : list.rows.length === 0 ? (
        <EmptyState
          icon={<Bell />}
          title={t("emptyTitle")}
          description={kind ? t("emptyKind") : view === "unread" ? t("emptyUnread") : t("empty")}
        />
      ) : (
        <ul aria-label={t("title")} className="surface-card divide-y divide-separator">
          {list.rows.map((one) => {
            const what = sentence(one);
            const named = (action: string) => t("actionsFor", { action, what });
            return (
              <NotificationLine
                key={one.id}
                one={one}
                onFollow={() => {
                  if (!one.read) mark.mutate({ id: one.id, read: true });
                }}
              >
                <div className="flex shrink-0">
                  <IconButton
                    label={named(one.read ? t("unreadAgain") : t("read"))}
                    icon={one.read ? <RotateCcw aria-hidden /> : <Check aria-hidden />}
                    onClick={() => mark.mutate({ id: one.id, read: !one.read })}
                  />
                  <IconButton
                    label={named(t("delete"))}
                    icon={<Trash2 aria-hidden />}
                    onClick={() => remove.mutate(one.id)}
                  />
                </div>
              </NotificationLine>
            );
          })}
        </ul>
      )}
      <Pager
        hasPrevious={list.hasPrevious}
        hasNext={list.hasNext}
        onPrevious={list.previousPage}
        onNext={list.nextPage}
      />
      <p className="text-muted-foreground text-xs">{t("kept")}</p>
    </div>
  );
}
