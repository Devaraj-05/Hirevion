"use client";

import { Badge, Button, EmptyState } from "@hirevion/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import {
  type BatchSummary,
  DECISIONS,
  type Decision,
  getNotTold,
  listJobMessages,
  messageKeys,
  SEND_MAX,
} from "./api";
import { BatchDialog } from "./batch-dialog";
import { ComposeDialog } from "./compose-dialog";
import { StatusCounts, settling } from "./delivery";

const POLL_MS = 3_000;

/**
 * A job's Messages tab (Q42, Q112): who has been decided about and not told yet, and every email
 * sent to its candidates with what became of it. `canManage` is `candidates.manage`.
 */
export function JobMessages({
  jobId,
  canManage,
  active = true,
}: {
  jobId: string;
  canManage: boolean;
  /** False while the tab is kept mounted behind another: it doesn't poll then. */
  active?: boolean;
}) {
  const t = useTranslations("emails.job");
  const purposes = useTranslations("emails.purposes");
  const format = useFormatter();
  const queryClient = useQueryClient();
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);
  const [open, setOpen] = useState<string | null>(null);
  const [telling, setTelling] = useState<{ purpose: Decision; ids: string[] } | null>(null);
  const waiting = useQuery({
    queryKey: messageKeys.notTold(jobId),
    queryFn: () => getNotTold(jobId),
  });
  const page = useCursorPage(
    [...messageKeys.job(jobId), pageSize],
    (cursor) => listJobMessages(jobId, cursor, pageSize),
    (rows) => (active && rows.some((row) => settling(row.counts)) ? POLL_MS : false),
  );
  const untold = DECISIONS.filter((purpose) => (waiting.data?.[purpose].count ?? 0) > 0);

  const columns: GroupedColumn<BatchSummary>[] = [
    {
      id: "subject",
      header: t("subject"),
      cell: (row) => (
        <button
          type="button"
          onClick={() => setOpen(row.id)}
          className="grid min-w-48 gap-0.5 text-left hover:underline focus-visible:underline"
        >
          <span className="line-clamp-2 break-words font-medium">{row.subject}</span>
          {row.template_name ? (
            <span className="truncate text-muted-foreground text-xs">{row.template_name}</span>
          ) : null}
          <span className="sr-only">{t("openHint")}</span>
        </button>
      ),
    },
    {
      id: "purpose",
      header: t("about"),
      className: "w-36",
      cell: (row) => <Badge tone="neutral">{purposes(row.purpose)}</Badge>,
    },
    {
      id: "counts",
      header: t("state"),
      cell: (row) => <StatusCounts counts={row.counts} />,
    },
    {
      id: "sent",
      header: t("sent"),
      className: "hidden w-48 md:table-cell",
      cell: (row) => (
        <div className="grid gap-0.5 text-xs">
          <span>
            {format.dateTime(new Date(row.send_at ?? row.created_at), {
              dateStyle: "medium",
              timeStyle: "short",
            })}
          </span>
          <span className="truncate text-muted-foreground">
            {row.created_by_name ?? t("someone")}
          </span>
        </div>
      ),
    },
  ];

  return (
    <div className="grid gap-6">
      <section aria-labelledby="not-told" className="grid gap-3">
        <div className="grid gap-0.5">
          <h2 id="not-told" className="font-semibold text-[0.9375rem]">
            {t("untoldTitle")}
          </h2>
          <p className="text-muted-foreground text-xs">{t("untoldLead")}</p>
        </div>
        {waiting.isError ? (
          <QueryFailed onRetry={() => void waiting.refetch()} />
        ) : waiting.data && untold.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("untoldNone")}</p>
        ) : (
          <ul className="surface-card divide-y divide-separator">
            {untold.map((purpose) => (
              <li
                key={purpose}
                className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm"
              >
                <span>{t(`untold.${purpose}`, { count: waiting.data?.[purpose].count ?? 0 })}</span>
                {canManage ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      setTelling({ purpose, ids: waiting.data?.[purpose].application_ids ?? [] })
                    }
                  >
                    <Mail className="size-4" aria-hidden />
                    {t("tell", {
                      count: Math.min(waiting.data?.[purpose].count ?? 0, SEND_MAX),
                    })}
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="sent-messages" className="grid gap-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="grid gap-0.5">
            <h2 id="sent-messages" className="font-semibold text-[0.9375rem]">
              {t("title")}
            </h2>
            <p className="text-muted-foreground text-xs">{t("lead")}</p>
          </div>
          {canManage ? (
            <Link href="/settings/emails" className="text-primary text-sm hover:underline">
              {t("editTexts")}
            </Link>
          ) : null}
        </div>
        {page.error && page.rows.length === 0 ? (
          <QueryFailed onRetry={page.refetch} />
        ) : (
          <GroupedTable
            caption={t("caption")}
            columns={columns}
            rows={page.rows}
            getRowId={(row) => row.id}
            loading={page.isLoading}
            empty={
              <EmptyState
                className="border-0 py-6"
                icon={<Mail />}
                title={t("emptyTitle")}
                description={t("empty")}
              />
            }
            footer={
              <PageControls
                pageIndex={page.pageIndex}
                pageSize={pageSize}
                rowsOnPage={page.rows.length}
                total={undefined}
                hasPrevious={page.hasPrevious}
                hasNext={page.hasNext}
                onPrevious={page.previousPage}
                onNext={page.nextPage}
                onPageSize={setPageSize}
              />
            }
          />
        )}
      </section>
      {open ? <BatchDialog id={open} canManage={canManage} onClose={() => setOpen(null)} /> : null}
      {telling ? (
        <ComposeDialog
          applicationIds={telling.ids}
          purpose={telling.purpose}
          onClose={() => {
            setTelling(null);
            void queryClient.invalidateQueries({ queryKey: messageKeys.all });
          }}
        />
      ) : null}
    </div>
  );
}
