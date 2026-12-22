"use client";

import { Button, EmptyState } from "@hirevion/ui";
import { ClipboardCheck } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import {
  type InterviewSummary,
  interviewKeys,
  interviewsHref,
  listInterviews,
} from "@/interviews/assigned-api";
import { ResultBadge } from "@/interviews/result-control";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import { evaluationHref } from "./api";
import { ScoreText } from "./score";

const DASH = "—";

/** When an interview took place: when the candidate started, else its window's opening. */
export function heldAt(interview: Pick<InterviewSummary, "started_at" | "starts_at">): Date {
  return new Date(interview.started_at ?? interview.starts_at);
}

/**
 * The interviews that were held (completed, being evaluated, evaluated; C8-27), each opening its
 * evaluation: the candidate, the date, the AI's score in words and the Result. For one job (the
 * job's Evaluation tab and the Evaluation page once a job is chosen) or, without `jobId`, every
 * one the reader reaches, with the job. With `awaiting` it is the Interviews page's queue: only
 * those nobody has decided, the longest waiting first (ADR-0105). The Result is given on the
 * evaluation, where the evidence is.
 */
export function FinishedInterviews({
  jobId,
  awaiting = false,
  active = true,
}: {
  jobId?: string | undefined;
  awaiting?: boolean;
  /** False while the tab is kept mounted behind another. */
  active?: boolean;
}) {
  const t = useTranslations("evaluation.finished");
  const format = useFormatter();
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);
  const filter = {
    ...(jobId ? { job_id: jobId } : {}),
    status_group: awaiting ? ("awaiting" as const) : ("finished" as const),
  };
  const page = useCursorPage(
    [...interviewKeys.list, filter, pageSize],
    (cursor) => listInterviews({ ...filter, cursor, limit: pageSize }),
    // An interview being evaluated gets its score within moments.
    (rows) => (active && rows.some((row) => row.status === "evaluating") ? 10_000 : false),
  );

  const columns: GroupedColumn<InterviewSummary>[] = [
    {
      id: "candidate",
      header: t("candidate"),
      cell: (row) => (
        <div className="grid min-w-48">
          <Link
            href={evaluationHref({
              job: row.job_id,
              interview: row.id,
              queue: awaiting ? (jobId ? "job" : "all") : undefined,
            })}
            className="w-fit truncate font-medium text-accent hover:underline"
          >
            {row.candidate.name}
          </Link>
          <span className="truncate text-muted-foreground text-xs">
            {row.candidate_email ?? row.reference}
          </span>
          {jobId ? null : (
            <span className="max-w-56 truncate text-muted-foreground text-xs xl:hidden">
              {row.job_title}
            </span>
          )}
        </div>
      ),
    },
    ...(jobId
      ? []
      : [
          {
            id: "job",
            header: t("job"),
            // Under the name while there is no room for a column of its own.
            className: "hidden max-w-56 truncate xl:table-cell",
            cell: (row: InterviewSummary) => row.job_title,
          },
        ]),
    {
      id: "date",
      header: t("date"),
      className: "whitespace-nowrap",
      cell: (row) => format.dateTime(heldAt(row), { dateStyle: "medium", timeStyle: "short" }),
    },
    {
      id: "score",
      header: t("score"),
      className: "whitespace-nowrap",
      cell: (row) => <ScoreText score={row.overall_score} />,
    },
    {
      id: "result",
      header: t("result"),
      cell: (row) => (row.hiring_status ? <ResultBadge interview={row} /> : DASH),
    },
  ];

  const rows = page.rows;
  if (page.error && rows.length === 0) return <QueryFailed onRetry={page.refetch} />;
  return (
    <GroupedTable
      caption={awaiting ? t("captionAwaiting") : jobId ? t("caption") : t("captionAll")}
      columns={columns}
      rows={rows}
      getRowId={(row) => row.id}
      loading={page.isLoading}
      empty={
        <EmptyState
          className="border-0 py-6"
          icon={<ClipboardCheck />}
          title={awaiting ? t("awaitingTitle") : t("emptyTitle")}
          description={awaiting ? t("awaitingEmpty") : t("empty")}
          action={
            awaiting ? (
              <Button asChild variant="secondary">
                <Link href={interviewsHref({ job: jobId, view: "all" })}>{t("seeAll")}</Link>
              </Button>
            ) : undefined
          }
        />
      }
      footer={
        <PageControls
          pageIndex={page.pageIndex}
          pageSize={pageSize}
          rowsOnPage={rows.length}
          hasPrevious={page.hasPrevious}
          hasNext={page.hasNext}
          onPrevious={page.previousPage}
          onNext={page.nextPage}
          onPageSize={setPageSize}
        />
      }
    />
  );
}
