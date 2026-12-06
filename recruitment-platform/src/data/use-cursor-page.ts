"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";

/** One page of a cursor-paginated API list (ADR-0010). */
export interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
}

const NO_ROWS: never[] = [];

/**
 * Pages through a cursor-paginated list. The API only goes forward, so the cursors already
 * visited are kept as a stack for going back, and its depth is the page index. A new query
 * (other filters, sort or page size) starts over. `poll` says, from the page's rows, how often
 * to read it again (e.g. while some row is still being processed), or false. `page` is the
 * whole response shown, for a list that sends more than its rows (the Recruiters' totals).
 */
export function useCursorPage<T, Extra extends object = object>(
  queryKey: readonly unknown[],
  fetchPage: (cursor: string | null) => Promise<CursorPage<T> & Extra>,
  poll?: (rows: readonly T[]) => number | false,
) {
  const key = JSON.stringify(queryKey);
  const [stack, setStack] = useState<{ key: string; cursors: (string | null)[] }>({
    key,
    cursors: [null],
  });
  const cursors = stack.key === key ? stack.cursors : [null];
  const cursor = cursors.at(-1) ?? null;

  const query = useQuery({
    queryKey: [...queryKey, { cursor }],
    queryFn: () => fetchPage(cursor),
    placeholderData: keepPreviousData,
    refetchInterval: poll ? (current) => poll(current.state.data?.items ?? NO_ROWS) : false,
  });
  const page = query.isPlaceholderData ? undefined : query.data;

  return {
    rows: (query.data?.items ?? NO_ROWS) as readonly T[],
    page: query.data,
    isLoading: query.isPending,
    isFetching: query.isFetching,
    error: query.error,
    refetch: () => void query.refetch(),
    pageIndex: cursors.length - 1,
    hasNext: Boolean(page?.next_cursor),
    hasPrevious: cursors.length > 1,
    nextPage() {
      const next = page?.next_cursor;
      if (next) setStack({ key, cursors: [...cursors, next] });
    },
    previousPage() {
      if (cursors.length > 1) setStack({ key, cursors: cursors.slice(0, -1) });
    },
  };
}
