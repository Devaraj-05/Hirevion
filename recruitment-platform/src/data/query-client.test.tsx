import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { AppQueryClient } from "./query-client";

afterEach(() => vi.restoreAllMocks());

/** Answers one call at a time, when the test says so. */
function answers() {
  const waiting: ((status: string) => void)[] = [];
  const queryFn = vi.fn(() => new Promise<string>((resolve) => waiting.push(resolve)));
  return { queryFn, answer: (call: number, status: string) => waiting[call]?.(status) };
}

function Status({ queryFn }: { queryFn: () => Promise<string> }) {
  const { data, isError } = useQuery({ queryKey: ["people", "filtered"], queryFn });
  return <p>{isError ? "failed" : (data ?? "loading")}</p>;
}

test("a change made while a list first loads is in what the list shows", async () => {
  const client = new AppQueryClient();
  const { queryFn, answer } = answers();
  render(
    <QueryClientProvider client={client}>
      <Status queryFn={queryFn} />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(1));

  // Somebody is deactivated: the first answer was read before that, and comes after it.
  const refreshed = client.invalidateQueries({ queryKey: ["people"] });
  answer(0, "Active");
  await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(2));
  expect(screen.queryByText("Active")).not.toBeInTheDocument();
  expect(screen.queryByText("failed")).not.toBeInTheDocument();

  answer(1, "Deactivated");
  await refreshed;
  expect(await screen.findByText("Deactivated")).toBeInTheDocument();
  expect(queryFn).toHaveBeenCalledTimes(2);
});

test("a list that is there is read again, and stays on screen meanwhile", async () => {
  const client = new AppQueryClient();
  const { queryFn, answer } = answers();
  render(
    <QueryClientProvider client={client}>
      <Status queryFn={queryFn} />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(1));
  answer(0, "Active");
  expect(await screen.findByText("Active")).toBeInTheDocument();

  const refreshed = client.invalidateQueries({ queryKey: ["people"] });
  await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(2));
  expect(screen.getByText("Active")).toBeInTheDocument();
  answer(1, "Deactivated");
  await refreshed;
  expect(await screen.findByText("Deactivated")).toBeInTheDocument();
});

test("what the change doesn't touch goes on loading", async () => {
  const client = new AppQueryClient();
  const { queryFn, answer } = answers();
  render(
    <QueryClientProvider client={client}>
      <Status queryFn={queryFn} />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(1));
  await client.invalidateQueries({ queryKey: ["jobs"] });
  answer(0, "Active");
  expect(await screen.findByText("Active")).toBeInTheDocument();
  expect(queryFn).toHaveBeenCalledTimes(1);
});
