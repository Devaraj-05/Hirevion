import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { type ReactNode, useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { resetNavigation, router } from "@/test/navigation";
import type { CursorPage } from "./use-cursor-page";
import { type PageAt, useListPage, useUrlPageAddress } from "./use-list-page";

const FIVE: Record<string, CursorPage<string>> = {
  first: { items: ["a", "b"], next_cursor: "c2" },
  c2: { items: ["c", "d"], next_cursor: "c3" },
  c3: { items: ["e"], next_cursor: null },
};

function fetcher() {
  return vi.fn(async (cursor: string | null, _limit: number) => {
    const page = FIVE[cursor ?? "first"];
    if (!page) throw new Error(`no page ${cursor}`);
    return page;
  });
}

function inside(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
}

/** A list whose address behaves like the browser's: what is written can be read again. */
function useHarness(props: {
  fetchPage: ReturnType<typeof fetcher>;
  query?: string;
  start?: PageAt;
  active?: boolean;
  /** Somebody followed a link: the address says this now. */
  followed?: PageAt;
}) {
  const [at, setAt] = useState<PageAt>(props.start ?? { index: 0, size: 25 });
  const [followed, setFollowed] = useState(props.followed);
  let now = at;
  if (props.followed !== followed) {
    setFollowed(props.followed);
    if (props.followed) {
      now = props.followed;
      setAt(props.followed);
    }
  }
  const list = useListPage(["jobs", props.query ?? "all"], props.fetchPage, {
    address: { at: now, write: setAt },
    active: props.active ?? true,
  });
  return { ...list, address: now };
}

describe("useListPage", () => {
  it("writes the page and the page size to the address", async () => {
    const fetchPage = fetcher();
    const { result } = renderHook(useHarness, {
      wrapper: inside(),
      initialProps: { fetchPage },
    });
    await waitFor(() => expect(result.current.rows).toEqual(["a", "b"]));
    expect(fetchPage).toHaveBeenLastCalledWith(null, 25);

    act(() => result.current.controls.onNext());
    await waitFor(() => expect(result.current.rows).toEqual(["c", "d"]));
    expect(result.current.address).toEqual({ index: 1, size: 25 });
    expect(result.current.controls).toMatchObject({
      pageIndex: 1,
      hasPrevious: true,
      hasNext: true,
    });

    act(() => result.current.controls.onPrevious());
    await waitFor(() => expect(result.current.rows).toEqual(["a", "b"]));
    expect(result.current.address).toEqual({ index: 0, size: 25 });

    act(() => result.current.controls.onNext());
    act(() => result.current.controls.onPageSize(50));
    await waitFor(() => expect(fetchPage).toHaveBeenLastCalledWith(null, 50));
    expect(result.current.address).toEqual({ index: 0, size: 50 });
  });

  it("opens at the page the address names, reading forward to it", async () => {
    const fetchPage = fetcher();
    const { result } = renderHook(useHarness, {
      wrapper: inside(),
      initialProps: { fetchPage, start: { index: 2, size: 25 } },
    });
    expect(result.current.isLoading).toBe(true);
    await waitFor(() => expect(result.current.rows).toEqual(["e"]));
    expect(fetchPage.mock.calls.map(([cursor]) => cursor)).toEqual([null, "c2", "c3"]);
    expect(result.current.controls).toMatchObject({ pageIndex: 2, hasNext: false });
    act(() => result.current.controls.onPrevious());
    await waitFor(() => expect(result.current.rows).toEqual(["c", "d"]));
  });

  it("comes back to its page without reading the way there again", async () => {
    const fetchPage = fetcher();
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    });
    const first = renderHook(useHarness, { wrapper: inside(client), initialProps: { fetchPage } });
    await waitFor(() => expect(first.result.current.rows).toEqual(["a", "b"]));
    act(() => first.result.current.controls.onNext());
    await waitFor(() => expect(first.result.current.rows).toEqual(["c", "d"]));
    first.unmount();
    fetchPage.mockClear();
    const again = renderHook(useHarness, {
      wrapper: inside(client),
      initialProps: { fetchPage, start: { index: 1, size: 25 } },
    });
    await waitFor(() => expect(again.result.current.rows).toEqual(["c", "d"]));
    expect(fetchPage).not.toHaveBeenCalled();
  });

  it("shows the last page there is, and says so in the address, when the list got shorter", async () => {
    const fetchPage = fetcher();
    const { result } = renderHook(useHarness, {
      wrapper: inside(),
      initialProps: { fetchPage, start: { index: 9, size: 25 } },
    });
    await waitFor(() => expect(result.current.rows).toEqual(["e"]));
    await waitFor(() => expect(result.current.address).toEqual({ index: 2, size: 25 }));
  });

  it("starts over when the query changes, but follows an address that names a page", async () => {
    const fetchPage = fetcher();
    const { result, rerender } = renderHook(useHarness, {
      wrapper: inside(),
      initialProps: { fetchPage, query: "open" } as Parameters<typeof useHarness>[0],
    });
    await waitFor(() => expect(result.current.rows).toEqual(["a", "b"]));
    act(() => result.current.controls.onNext());
    await waitFor(() => expect(result.current.rows).toEqual(["c", "d"]));

    rerender({ fetchPage, query: "paused" });
    await waitFor(() => expect(result.current.rows).toEqual(["a", "b"]));
    expect(result.current.controls.pageIndex).toBe(0);

    // Back to a view that had another query and its own page, both at once.
    rerender({ fetchPage, query: "open", followed: { index: 2, size: 25 } });
    await waitFor(() => expect(result.current.rows).toEqual(["e"]));
    expect(result.current.controls.pageIndex).toBe(2);
  });

  it("keeps its page behind another tab, and names it again when it is back", async () => {
    const fetchPage = fetcher();
    const { result, rerender } = renderHook(useHarness, {
      wrapper: inside(),
      initialProps: { fetchPage } as Parameters<typeof useHarness>[0],
    });
    await waitFor(() => expect(result.current.rows).toEqual(["a", "b"]));
    act(() => result.current.controls.onNext());
    await waitFor(() => expect(result.current.rows).toEqual(["c", "d"]));

    const blank = { index: 0, size: 25 } as const;
    rerender({ fetchPage, active: false, followed: blank });
    expect(result.current.controls.pageIndex).toBe(1);
    rerender({ fetchPage, active: true, followed: blank });
    await waitFor(() => expect(result.current.address).toEqual({ index: 1, size: 25 }));
    expect(result.current.rows).toEqual(["c", "d"]);
  });

  it("offers to try again when the way to the page can't be read", async () => {
    const fetchPage = fetcher();
    fetchPage.mockRejectedValueOnce(new Error("offline"));
    const { result } = renderHook(useHarness, {
      wrapper: inside(),
      initialProps: { fetchPage, start: { index: 1, size: 25 } },
    });
    await waitFor(() => expect(result.current.error).toBeTruthy());
    act(() => result.current.refetch());
    await waitFor(() => expect(result.current.rows).toEqual(["c", "d"]));
  });
});

describe("useUrlPageAddress", () => {
  beforeEach(() => resetNavigation("/jobs"));

  it("reads the page and the size, and nothing it doesn't know", () => {
    const read = (search: string) => {
      resetNavigation("/jobs", search);
      return renderHook(() => useUrlPageAddress()).result.current.at;
    };
    expect(read("")).toEqual({ index: 0, size: 25 });
    expect(read("page=3&size=50")).toEqual({ index: 2, size: 50 });
    for (const odd of ["page=0", "page=-2", "page=1.5", "page=x", "page=1e3", "size=7"]) {
      expect(read(odd)).toEqual({ index: 0, size: 25 });
    }
  });

  it("replaces the address, keeping everything else and leaving out what is usual", () => {
    resetNavigation("/jobs", "status=open&page=2");
    const { result } = renderHook(() => useUrlPageAddress());
    result.current.write({ index: 3, size: 100 });
    expect(router.replace).toHaveBeenLastCalledWith("/jobs?status=open&page=4&size=100", {
      scroll: false,
    });
    result.current.write({ index: 0, size: 25 });
    expect(router.replace).toHaveBeenLastCalledWith("/jobs?status=open", { scroll: false });
  });

  it("gives a second list on the page names of its own", () => {
    resetNavigation("/jobs/j-1", "tab=ranking&page=2&unranked-page=3");
    const { result } = renderHook(() => useUrlPageAddress("unranked-"));
    expect(result.current.at).toEqual({ index: 2, size: 25 });
    result.current.write({ index: 0, size: 25 });
    expect(router.replace).toHaveBeenLastCalledWith("/jobs/j-1?tab=ranking&page=2", {
      scroll: false,
    });
  });
});
