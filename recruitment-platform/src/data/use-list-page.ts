"use client";

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { PAGE_SIZES, type PageSize } from "@/ui/page-controls";
import type { CursorPage } from "./use-cursor-page";

/** Where a list stands: which page, from 0, and how many rows a page has. */
export interface PageAt {
  index: number;
  size: PageSize;
}

/** The part of the address that says where a list stands, and changing it. */
export interface PageAddress {
  at: PageAt;
  write: (next: PageAt) => void;
}

const NO_ROWS: never[] = [];
/** A page read this recently is good enough to step over on the way to a later one. */
const STEP_FRESH_MS = 5 * 60_000;
/** The most pages read on the way to the one a link names. */
const STEPS_MOST = 100;

/** The page number and page size as an address writes them; anything odd is the usual. */
export function readPageAt(page: string | null, size: string | null): PageAt {
  const number = page && /^\d{1,6}$/.test(page) ? Number(page) : 1;
  const rows = PAGE_SIZES.find((one) => String(one) === size);
  return { index: Math.max(number, 1) - 1, size: rows ?? PAGE_SIZES[0] };
}

/** `?page=3&size=50`, left out while they are the first page and the usual size. A second list
 * on the same page has a `prefix` of its own. */
export function useUrlPageAddress(prefix = ""): PageAddress {
  const search = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const [page, size] = [`${prefix}page`, `${prefix}size`];
  return {
    at: readPageAt(search.get(page), search.get(size)),
    write(next) {
      const params = new URLSearchParams(search.toString());
      if (next.index > 0) params.set(page, String(next.index + 1));
      else params.delete(page);
      if (next.size !== PAGE_SIZES[0]) params.set(size, String(next.size));
      else params.delete(size);
      const query = params.toString();
      router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
    },
  };
}

const same = (one: PageAt, other: PageAt) => one.index === other.index && one.size === other.size;

/**
 * A cursor-paginated list whose page and page size live in the address, so Back, a reload and a
 * link open the same rows (C9-12). The address names a page number, never the API's cursor: a
 * cursor carries the last row's sort key, which can be a person's name. The cursor of a page not
 * visited yet is found by reading forward to it; pages read before are still in the cache, so
 * coming back costs nothing.
 *
 * Another query (filters, sort) starts at the first page, unless the address changed with it and
 * names a page. A list kept mounted behind another tab (`active` false) leaves the address
 * alone, and names its page there again once it is back. `poll` is `useCursorPage`'s.
 */
export function useListPage<T, Extra extends object = object>(
  queryKey: readonly unknown[],
  fetchPage: (cursor: string | null, limit: number) => Promise<CursorPage<T> & Extra>,
  {
    address,
    active = true,
    poll,
  }: {
    address: PageAddress;
    active?: boolean;
    poll?: ((rows: readonly T[]) => number | false) | undefined;
  },
) {
  const client = useQueryClient();
  const key = JSON.stringify(queryKey);
  const [state, setState] = useState(() => ({
    key,
    /** What the address said when it was last followed. */
    seen: address.at,
    active,
    at: address.at,
    /** The cursors of the pages from the first on, as far as they are known. */
    cursors: [null] as (string | null)[],
    /** The address doesn't say yet where the list stands. */
    unwritten: false,
  }));

  let now = state;
  if (active && !now.active && same(address.at, { index: 0, size: PAGE_SIZES[0] })) {
    now = { ...now, active, seen: address.at, unwritten: !same(now.at, address.at) };
  } else if (active !== now.active) {
    now = { ...now, active };
  }
  const moved = active && !same(address.at, now.seen);
  if (moved || key !== now.key) {
    const at = moved ? address.at : { ...now.at, index: 0 };
    const known = key === now.key && at.size === now.at.size;
    now = {
      ...now,
      key,
      seen: active ? address.at : now.seen,
      at,
      cursors: known ? now.cursors : [null],
      unwritten: false,
    };
  }

  const { index, size } = now.at;
  const finding = index >= now.cursors.length;
  const pageKey = (cursor: string | null) => [...queryKey, size, { cursor }];
  const way = useQuery({
    queryKey: ["list-page", ...queryKey, size, index],
    enabled: finding,
    gcTime: 0,
    queryFn: async () => {
      const found = [...now.cursors];
      for (let step = 0; found.length <= index && step < STEPS_MOST; step += 1) {
        const cursor = found.at(-1) ?? null;
        const page = await client.fetchQuery({
          queryKey: pageKey(cursor),
          queryFn: () => fetchPage(cursor, size),
          staleTime: STEP_FRESH_MS,
        });
        if (!page.next_cursor) break;
        found.push(page.next_cursor);
      }
      return found;
    },
  });
  if (finding && way.data) {
    // The list may have got shorter since the address was written: its last page, then.
    const last = Math.min(index, way.data.length - 1);
    now = {
      ...now,
      cursors: way.data,
      at: { index: last, size },
      unwritten: now.unwritten || last !== index,
    };
  }
  if (now !== state) setState(now);

  const { unwritten, at } = now;
  const { write } = address;
  // biome-ignore lint/correctness/useExhaustiveDependencies: written once, when the list finds the address behind; `write` is new on every render
  useEffect(() => {
    if (!unwritten || !active) return;
    write(at);
    setState((current) => ({ ...current, unwritten: false }));
  }, [unwritten, active]);

  const lost = now.at.index >= now.cursors.length;
  const cursor = now.cursors[now.at.index] ?? null;
  const query = useQuery({
    queryKey: pageKey(cursor),
    queryFn: () => fetchPage(cursor, size),
    enabled: !lost,
    placeholderData: keepPreviousData,
    refetchInterval: poll ? (current) => poll(current.state.data?.items ?? NO_ROWS) : false,
  });
  const page = query.isPlaceholderData ? undefined : query.data;
  const shown = lost ? undefined : query.data;

  function go(next: PageAt, cursors: (string | null)[]) {
    setState((current) => ({ ...current, at: next, cursors, unwritten: false }));
    if (active) write(next);
  }
  const rows = (shown?.items ?? NO_ROWS) as readonly T[];
  const hasPrevious = now.at.index > 0;
  const hasNext = !lost && Boolean(page?.next_cursor);

  return {
    rows,
    page: shown,
    isLoading: lost ? !way.isError : query.isPending,
    isFetching: way.isFetching || query.isFetching,
    error: lost ? way.error : query.error,
    refetch: () => void (lost ? way.refetch() : query.refetch()),
    /** What `PageControls` needs, but for the list's total. */
    controls: {
      pageIndex: now.at.index,
      pageSize: size,
      rowsOnPage: rows.length,
      hasPrevious,
      hasNext,
      onPrevious() {
        if (hasPrevious) go({ index: now.at.index - 1, size }, now.cursors);
      },
      onNext() {
        const next = page?.next_cursor;
        if (!next || lost) return;
        go({ index: now.at.index + 1, size }, [...now.cursors.slice(0, now.at.index + 1), next]);
      },
      onPageSize(rowsPerPage: PageSize) {
        go({ index: 0, size: rowsPerPage }, [null]);
      },
    },
  };
}
