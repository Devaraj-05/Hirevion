"use client";

import { Button, Dialog, DialogContent, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock } from "lucide-react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { clockRange } from "@/ui/zones";
import { interviewKeys } from "./assigned-api";
import {
  addTimes,
  type BookingPage,
  bookingKeys,
  listBookingPages,
  removeTime,
  setPageOpen,
} from "./booking-api";
import { AddTime, RemoveTime } from "./booking-fields";

const POLL_MS = 60_000;

/** How many places of a page are taken, and how many there are. */
function taken(page: BookingPage): number {
  return page.times.reduce((sum, one) => sum + one.people.length, 0);
}

/**
 * The times this job's candidates choose from (Q109, ADR-0122), above its interviews: how they
 * fill up, and who still has to choose. Nothing is shown for a job that offers none.
 */
export function OfferedTimes({ jobId, active }: { jobId: string; active: boolean }) {
  const t = useTranslations("interviews.booking.panel");
  const [open, setOpen] = useState<string | null>(null);
  const pages = useQuery({
    queryKey: bookingKeys.pages(jobId),
    queryFn: () => listBookingPages(jobId),
    refetchInterval: active ? POLL_MS : false,
  });
  // The tab stays in the page while another is shown: what it says is brought up to date when
  // it is opened again.
  const { refetch } = pages;
  useEffect(() => {
    if (active) void refetch();
  }, [active, refetch]);
  // One that is over, with nobody left to choose, has nothing more to say.
  const shown = (pages.data ?? []).filter(
    (page) => page.choosing > 0 || page.free > 0 || page.id === open,
  );
  const managed = shown.find((page) => page.id === open);
  if (shown.length === 0) return null;
  return (
    <section aria-label={t("title")} className="mb-4 grid gap-2">
      {shown.map((page) => (
        <div
          key={page.id}
          className="flex flex-wrap items-center gap-x-4 gap-y-2 surface-card bg-surface px-4 py-3 text-sm"
        >
          <CalendarClock className="size-5 text-muted-foreground" aria-hidden />
          <p className="min-w-0 flex-1">
            <span className="font-medium">
              {page.choosing === 0 ? t("chosen") : page.is_open ? t("open") : t("closed")}
            </span>{" "}
            <span className="text-muted-foreground">
              {t("counts", { taken: taken(page), free: page.free, choosing: page.choosing })}
            </span>{" "}
            {page.no_time > 0 ? (
              <span className="font-medium text-warning">
                {t("noTime", { count: page.no_time })}
              </span>
            ) : null}
          </p>
          <Button variant="secondary" onClick={() => setOpen(page.id)}>
            {t("manage")}
          </Button>
        </div>
      ))}
      {managed ? <ManageTimes jobId={jobId} page={managed} onClose={() => setOpen(null)} /> : null}
    </section>
  );
}

function ManageTimes({
  jobId,
  page,
  onClose,
}: {
  jobId: string;
  page: BookingPage;
  onClose: () => void;
}) {
  const t = useTranslations("interviews.booking.manage");
  const format = useFormatter();
  const locale = useLocale();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const change = useMutation({
    mutationFn: (act: () => Promise<BookingPage>) => act(),
    onSuccess: (now) => {
      queryClient.setQueryData<BookingPage[]>(bookingKeys.pages(jobId), (pages) =>
        pages?.map((one) => (one.id === now.id ? now : one)),
      );
      void queryClient.invalidateQueries({ queryKey: interviewKeys.list });
    },
    onError: (error) => {
      void queryClient.invalidateQueries({ queryKey: bookingKeys.pages(jobId) });
      problems.show(error);
    },
  });
  const days = new Map<string, BookingPage["times"]>();
  for (const one of page.times) {
    const day = format.dateTime(new Date(one.starts_at), {
      weekday: "long",
      day: "numeric",
      month: "long",
    });
    days.set(day, [...(days.get(day) ?? []), one]);
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("title")}
        description={t("description", { count: page.per_time, minutes: page.slot_minutes })}
        closeLabel={t("close")}
      >
        <div className="grid gap-5">
          {page.no_time > 0 ? (
            <p className="rounded-xl bg-warning-subtle px-4 py-3 text-sm">
              {t("noTime", { count: page.no_time })}
            </p>
          ) : null}
          <ul className="grid max-h-80 gap-4 overflow-y-auto">
            {[...days].map(([day, times]) => (
              <li key={day} className="grid gap-1 text-sm">
                <p className="font-medium">{day}</p>
                <ul className="divide-y divide-border">
                  {times.map((one) => {
                    const time = clockRange(new Date(one.starts_at), new Date(one.ends_at), locale);
                    return (
                      <li key={one.id} className="flex min-h-10 items-center gap-3 py-1">
                        <span className="w-40 shrink-0 tabular-nums">{time}</span>
                        <span className="min-w-0 flex-1 text-muted-foreground">
                          {one.people.length > 0
                            ? format.list(one.people.map((who) => who.name))
                            : t("free")}
                        </span>
                        {one.people.length === 0 ? (
                          <RemoveTime
                            label={t("remove", { day, time })}
                            busy={change.isPending}
                            onRemove={() => change.mutate(() => removeTime(page.id, one.id))}
                          />
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              </li>
            ))}
          </ul>
          <AddTime
            busy={change.isPending}
            onAdd={async (iso) => {
              await change.mutateAsync(() => addTimes(page.id, [iso]));
              toast.success(t("added"), {});
            }}
          />
          <div className="flex flex-wrap items-center justify-between gap-3 border-border border-t pt-4">
            <Button
              variant="ghost"
              disabled={change.isPending}
              onClick={() => change.mutate(() => setPageOpen(page.id, !page.is_open))}
            >
              {page.is_open ? t("stop") : t("start")}
            </Button>
            <Button onClick={onClose}>{t("done")}</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
