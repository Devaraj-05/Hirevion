"use client";

import { Badge } from "@hirevion/ui";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { sawUpdates } from "./api";
import type { PortalUpdate } from "./server";

const SHOWN = 5;
/** Where a line leads, if there is more to see than the interviews above it. */
const PAGES: Partial<Record<PortalUpdate["kind"], string>> = {
  request_answered: "/requests",
  report: "/report",
};

/** What is new for the candidate (audit Q115, ADR-0152): the same news as in their emails, for
 * whoever missed one. Looking at it is enough for it to stop being new. */
export function Updates({ updates }: { updates: PortalUpdate[] }) {
  const t = useTranslations("portal.updates");
  const format = useFormatter();
  const id = useId();
  const [all, setAll] = useState(false);
  const latest = updates[0];
  const until = latest?.new ? latest.at : null;
  useEffect(() => {
    if (until) void sawUpdates(until);
  }, [until]);
  if (!latest) return null;
  const shown = all ? updates : updates.slice(0, SHOWN);
  return (
    <section aria-labelledby={id} className="mt-8 grid gap-3 text-sm">
      <h2 id={id} className="font-semibold text-[1.0625rem]">
        {t("title")}
      </h2>
      <ul className="surface-card divide-y divide-separator bg-surface">
        {shown.map((update, index) => {
          const says = t(`kinds.${update.kind}`, { job: update.job_title ?? "" });
          const page = PAGES[update.kind];
          return (
            // Two can carry the same time, when one change sent both.
            // biome-ignore lint/suspicious/noArrayIndexKey: the order is the server's own
            <li key={`${update.at}-${index}`} className="flex items-start gap-3 px-4 py-3">
              <div className="grid min-w-0 flex-1 gap-0.5">
                <p className="break-words">
                  {page ? (
                    <Link href={page} className="font-medium text-primary underline">
                      {says}
                    </Link>
                  ) : (
                    says
                  )}
                </p>
                <p className="text-muted-foreground text-xs">
                  {format.dateTime(new Date(update.at), {
                    dateStyle: "medium",
                    timeStyle: "short",
                  })}
                </p>
              </div>
              {update.new ? <Badge tone="info">{t("new")}</Badge> : null}
            </li>
          );
        })}
      </ul>
      {updates.length > SHOWN && !all ? (
        <button
          type="button"
          className="min-h-6 w-fit text-primary underline"
          onClick={() => setAll(true)}
        >
          {t("more", { count: updates.length - SHOWN })}
        </button>
      ) : null}
    </section>
  );
}
