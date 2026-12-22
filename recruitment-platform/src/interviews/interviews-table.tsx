"use client";

import {
  Badge,
  cn,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  EmptyState,
  IconButton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Ellipsis } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { evaluationHref } from "@/evaluation/api";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import {
  type InterviewStatus,
  type InterviewSummary,
  interviewActions,
  interviewKeys,
  listInterviews,
  STATUS_TONES,
  sendInvitation,
} from "./assigned-api";
import { CancelDialog, RescheduleDialog } from "./interview-dialogs";
import { scoreBand } from "./report-model";
import { ResultBadge, ResultControl } from "./result-control";

const DASH = "—";
const POLL_MS = 10_000;
/** Interviews that are under way: the list reads itself again while one is. */
const MOVING: ReadonlySet<InterviewStatus> = new Set(["in_progress", "interrupted", "evaluating"]);
/** Interviews that ended: their evaluation can be opened. */
const FINISHED: ReadonlySet<InterviewStatus> = new Set(["completed", "evaluating", "evaluated"]);

type Asking = { kind: "reschedule" | "cancel"; interview: InterviewSummary } | null;

/**
 * A job's interviews (PRD §24, §72; C8-26): each candidate with their email, the window, the
 * interview's status, the AI's score in words and the Result, with a menu of what may still be
 * done. A held interview's name opens its evaluation, where its Result is given; only one that
 * was never held (no evidence to read) has its Result given here (ADR-0105). Without `jobId` it lists every interview the reader reaches, with the job. `canManage`
 * is `interviews.manage` (resend, reschedule, cancel) and `canReview` `reports.interview.view`
 * (open the evaluation); the results come from the API, which checks every change again.
 */
export function InterviewsTable({
  jobId,
  canManage,
  canReview,
  active = true,
}: {
  jobId?: string | undefined;
  canManage: boolean;
  canReview: boolean;
  /** False while the tab is kept mounted behind another: it doesn't poll then. */
  active?: boolean;
}) {
  const t = useTranslations("interviews.table");
  const statuses = useTranslations("interviews.assigned.statuses");
  const assigned = useTranslations("interviews.assigned");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);
  const [asking, setAsking] = useState<Asking>(null);
  const filter = jobId ? { job_id: jobId } : {};
  const page = useCursorPage(
    [...interviewKeys.list, filter, pageSize],
    (cursor) => listInterviews({ ...filter, cursor, limit: pageSize }),
    (rows) => (active && rows.some((row) => MOVING.has(row.status)) ? POLL_MS : false),
  );

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: interviewKeys.list });
    void queryClient.invalidateQueries({ queryKey: interviewKeys.dashboard });
  }
  function changed(message: string) {
    setAsking(null);
    refresh();
    toast.success(message, {});
  }
  const invite = useMutation({
    mutationFn: (id: string) => sendInvitation(id),
    onSuccess: () => changed(assigned("invitationSent")),
    onError: problems.show,
  });

  const columns: GroupedColumn<InterviewSummary>[] = [
    {
      id: "candidate",
      header: t("candidate"),
      cell: (row) => (
        <div className="grid min-w-48">
          {canReview && FINISHED.has(row.status) ? (
            <Link
              href={evaluationHref({ job: row.job_id, interview: row.id })}
              className="w-fit max-w-full truncate font-medium text-accent hover:underline"
            >
              {row.candidate.name}
            </Link>
          ) : (
            <span className="truncate font-medium">{row.candidate.name}</span>
          )}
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
      id: "window",
      header: t("window"),
      cell: (row) =>
        format.dateTimeRange(new Date(row.starts_at), new Date(row.expires_at), {
          dateStyle: "medium",
          timeStyle: "short",
        }),
    },
    {
      id: "status",
      header: t("status"),
      cell: (row) => <Badge tone={STATUS_TONES[row.status]}>{statuses(row.status)}</Badge>,
    },
    {
      id: "score",
      header: t("score"),
      className: cn("whitespace-nowrap", !jobId && "hidden xl:table-cell"),
      cell: (row) => {
        const band = scoreBand(row.overall_score);
        if (row.overall_score === null || row.overall_score === undefined || !band) return DASH;
        return (
          <span className="whitespace-nowrap">
            <span className="font-medium tabular-nums">
              {format.number(row.overall_score, {
                minimumFractionDigits: 1,
                maximumFractionDigits: 1,
              })}
            </span>{" "}
            <span className="text-muted-foreground text-xs">{t(`bands.${band}`)}</span>
          </span>
        );
      },
    },
    {
      id: "result",
      header: t("result"),
      cell: (row) =>
        !row.hiring_status ? (
          DASH
        ) : FINISHED.has(row.status) ? (
          <ResultBadge interview={row} />
        ) : (
          <ResultControl interview={row} onSaved={refresh} />
        ),
    },
    {
      id: "actions",
      header: <span className="sr-only">{t("actionsHeader")}</span>,
      align: "end",
      className: "w-12",
      cell: (row) => (
        <RowMenu
          interview={row}
          canManage={canManage}
          canReview={canReview}
          onInvite={() => invite.mutate(row.id)}
          onAsk={(kind) => setAsking({ kind, interview: row })}
        />
      ),
    },
  ];

  const rows = page.rows;
  return (
    <>
      {page.error && rows.length === 0 ? (
        <QueryFailed onRetry={page.refetch} />
      ) : (
        <GroupedTable
          caption={t("caption")}
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          loading={page.isLoading}
          empty={
            <EmptyState
              className="border-0 py-6"
              icon={<CalendarClock />}
              title={jobId ? t("emptyTitle") : t("emptyAllTitle")}
              description={t("empty")}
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
      )}
      {asking?.kind === "reschedule" ? (
        <RescheduleDialog
          interview={asking.interview}
          onCancel={() => setAsking(null)}
          onSaved={() => changed(assigned("rescheduledToast"))}
        />
      ) : null}
      {asking?.kind === "cancel" ? (
        <CancelDialog
          interview={asking.interview}
          onCancel={() => setAsking(null)}
          onSaved={() => changed(assigned("cancelledToast"))}
        />
      ) : null}
    </>
  );
}

/** What may still be done with one interview; nothing to do means no menu. */
function RowMenu({
  interview,
  canManage,
  canReview,
  onInvite,
  onAsk,
}: {
  interview: InterviewSummary;
  canManage: boolean;
  canReview: boolean;
  onInvite: () => void;
  onAsk: (kind: "reschedule" | "cancel") => void;
}) {
  const t = useTranslations("interviews.table");
  const assigned = useTranslations("interviews.assigned");
  const can = canManage
    ? interviewActions(interview.status)
    : { invite: false, reschedule: false, cancel: false };
  const evaluate = canReview && FINISHED.has(interview.status);
  if (!can.invite && !can.reschedule && !can.cancel && !evaluate) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <IconButton
          label={t("actions", { name: interview.candidate.name })}
          icon={<Ellipsis aria-hidden />}
        />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {can.invite ? (
          <DropdownMenuItem onSelect={onInvite}>
            {interview.status === "scheduled"
              ? assigned("sendInvitation")
              : assigned("resendInvitation")}
          </DropdownMenuItem>
        ) : null}
        {can.reschedule ? (
          <DropdownMenuItem onSelect={() => onAsk("reschedule")}>
            {assigned("reschedule")}
          </DropdownMenuItem>
        ) : null}
        {can.cancel ? (
          <DropdownMenuItem onSelect={() => onAsk("cancel")}>{assigned("cancel")}</DropdownMenuItem>
        ) : null}
        {evaluate ? (
          <DropdownMenuItem asChild>
            <Link href={evaluationHref({ job: interview.job_id, interview: interview.id })}>
              {t("openEvaluation")}
            </Link>
          </DropdownMenuItem>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
