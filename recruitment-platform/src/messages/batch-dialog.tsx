"use client";

import { Button, Dialog, DialogContent, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { QueryFailed } from "@/data/query-failed";
import { cancelMessage, getMessage, messageKeys } from "./api";
import { PeopleList, StatusCounts, settling } from "./delivery";
import { useMessageProblem } from "./problems";

const POLL_MS = 3_000;

/** One send: its words, everybody it was for, and stopping what hasn't gone yet. */
export function BatchDialog({
  id,
  canManage,
  onClose,
}: {
  id: string;
  canManage: boolean;
  onClose: () => void;
}) {
  const t = useTranslations("emails.batch");
  const format = useFormatter();
  const queryClient = useQueryClient();
  const problems = useMessageProblem();
  const batch = useQuery({
    queryKey: messageKeys.batch(id),
    queryFn: () => getMessage(id),
    refetchInterval: (query) =>
      query.state.data && settling(query.state.data.counts) ? POLL_MS : false,
  });
  const cancel = useMutation({
    mutationFn: () => cancelMessage(id),
    onSuccess: (now) => {
      queryClient.setQueryData(messageKeys.batch(id), now);
      toast.success(t("cancelled", { count: now.counts.cancelled ?? 0 }), {});
    },
    onError: (error) => {
      problems.show(error);
      void batch.refetch();
    },
    onSettled: () => void queryClient.invalidateQueries({ queryKey: messageKeys.all }),
  });
  const data = batch.data;
  const waiting = data?.counts.scheduled ?? 0;
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        className="w-[min(44rem,calc(100vw-2rem))]"
        title={data?.subject ?? t("title")}
        {...(data
          ? {
              description: t("by", {
                name: data.created_by_name ?? t("someone"),
                when: format.dateTime(new Date(data.created_at), {
                  dateStyle: "medium",
                  timeStyle: "short",
                }),
              }),
            }
          : {})}
        closeLabel={t("close")}
      >
        {batch.isError ? (
          <QueryFailed onRetry={() => void batch.refetch()} />
        ) : !data ? (
          <Skeleton className="h-72 w-full" />
        ) : (
          <div className="grid gap-5">
            <section className="grid gap-1.5">
              <h3 className="font-medium text-sm">{t("words")}</h3>
              <p className="max-h-48 overflow-y-auto whitespace-pre-wrap break-words rounded-xl bg-surface-muted p-4 text-sm">
                {data.body}
              </p>
            </section>
            <section className="grid gap-2">
              <h3 className="font-medium text-sm">{t("people", { count: data.items.length })}</h3>
              <div aria-live="polite">
                <StatusCounts counts={data.counts} />
              </div>
              <PeopleList items={data.items} />
            </section>
            <div className="flex flex-wrap items-center justify-end gap-2">
              {canManage && waiting > 0 ? (
                <Button
                  variant="danger"
                  disabled={cancel.isPending}
                  onClick={() => cancel.mutate()}
                >
                  {t("cancel", { count: waiting })}
                </Button>
              ) : null}
              <Button variant="secondary" onClick={onClose}>
                {t("close")}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
