"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { CirclePlay } from "lucide-react";
import { useFormatter } from "next-intl";
import { type ReactNode, useEffect } from "react";
import { getProctoringEvents, reviewKeys } from "@/review/api";
import { clock, eventOffset } from "@/review/sync";

/** What the Proctoring tab's sections share. */

/** The evidence links last five minutes (the API's signing); what a tab loaded, each load an
 * audited look, is reused for four. */
export const LINK_LIFETIME_MS = 5 * 60_000;
export const LINK_REUSE_MS = 4 * 60_000;

/** Every proctoring event, every page of them: the worst can only come first once all are here.
 * A page that fails is not asked for again by itself. */
export function useAllEvents(id: string) {
  const events = useInfiniteQuery({
    queryKey: reviewKeys.events(id),
    queryFn: ({ pageParam }) => getProctoringEvents(id, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const { hasNextPage, isFetchingNextPage, isFetchNextPageError, fetchNextPage } = events;
  useEffect(() => {
    if (!hasNextPage || isFetchingNextPage || isFetchNextPageError) return;
    // Several sections read the events: they share one request instead of restarting it.
    void fetchNextPage({ cancelRefetch: false });
  }, [hasNextPage, isFetchingNextPage, isFetchNextPageError, fetchNextPage]);
  return events;
}

/** A moment in the interview as a button that plays the conversation from there; without the
 * interview's start it is the time of day, as text. */
export function MomentButton({
  at,
  label,
  anchor,
  onJump,
}: {
  at: string;
  label: (time: string) => string;
  anchor: string | null;
  onJump: (ms: number) => void;
}) {
  const format = useFormatter();
  const offset = eventOffset(anchor, at);
  if (offset === null) {
    return (
      <span className="tabular-nums">{format.dateTime(new Date(at), { timeStyle: "short" })}</span>
    );
  }
  const ms = Math.max(0, offset);
  return (
    <button
      type="button"
      onClick={() => onJump(ms)}
      aria-label={label(clock(ms))}
      className="inline-flex min-h-7 items-center gap-1 rounded-full bg-accent-subtle px-2.5 font-medium text-accent-subtle-foreground text-xs tabular-nums transition-colors hover:bg-accent-subtle/70"
    >
      <CirclePlay aria-hidden className="size-3.5" />
      {clock(ms)}
    </button>
  );
}

export function SectionHeading({
  id,
  title,
  children,
}: {
  id: string;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="mb-3 grid gap-1">
      <h3 id={id} className="font-semibold text-[1.0625rem] tracking-tight">
        {title}
      </h3>
      {children}
    </div>
  );
}
