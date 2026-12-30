"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useAdminProblem } from "@/admin/problems";
import {
  deleteNotification,
  markAllRead,
  markNotification,
  type Notification,
  type NotificationKind,
  notificationKeys,
} from "./api";

/** What a notification says, in the reader's language. */
export function useSentence(): (one: Notification) => string {
  const t = useTranslations("notifications");
  const requests = useTranslations("portal.requests.kinds");
  const format = useFormatter();
  return (one) => {
    const said = (name: string) => String(one.details[name] ?? "");
    const request = said("request");
    const place =
      said("browser") && said("system")
        ? t("place", { browser: said("browser"), system: said("system") })
        : said("browser") || said("system") || t("unknownPlace");
    return t(`says.${one.kind}`, {
      who: one.candidate_name ?? t("someone"),
      count: one.count,
      how: said("how"),
      what: said("what"),
      name: said("name"),
      percent: said("percent"),
      // A date without a time: the same day wherever it is read.
      due: said("due")
        ? format.dateTime(new Date(said("due")), { dateStyle: "medium", timeZone: "UTC" })
        : "",
      request: requests.has(request as "support") ? requests(request as "support") : request,
      place,
    });
  };
}

/** Reading, un-reading and deleting: the bell and the page change together. */
export function useNotificationChanges() {
  const queryClient = useQueryClient();
  const problems = useAdminProblem();
  const onSettled = () => queryClient.invalidateQueries({ queryKey: notificationKeys.all });
  const options = { onSettled, onError: problems.show };
  const mark = useMutation({
    mutationFn: ({ id, read }: { id: string; read: boolean }) => markNotification(id, read),
    ...options,
  });
  const readAll = useMutation({
    mutationFn: ({ until, kind }: { until: string; kind: NotificationKind | null }) =>
      markAllRead(until, kind),
    ...options,
  });
  const remove = useMutation({ mutationFn: deleteNotification, ...options });
  return { mark, readAll, remove };
}
