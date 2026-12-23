"use client";

import { Skeleton } from "@hirevion/ui";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { QueryFailed } from "@/data/query-failed";

/** What every settings page has: a line about it, then its form once the settings are here, a
 * placeholder until then, or that they couldn't be loaded and a way to try again. */
export function SettingsPage<T>({
  intro,
  query,
  children,
}: {
  intro: ReactNode;
  query: UseQueryResult<T>;
  children: (value: T) => ReactNode;
}) {
  return (
    <div className="grid gap-6">
      <p className="text-muted-foreground text-sm">{intro}</p>
      {query.data !== undefined ? (
        children(query.data)
      ) : query.isError ? (
        <QueryFailed onRetry={() => void query.refetch()} />
      ) : (
        <Skeleton className="h-64 w-full" />
      )}
    </div>
  );
}
