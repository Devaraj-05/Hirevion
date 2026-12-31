"use client";

import {
  Badge,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  EmptyState,
  IconButton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Ellipsis } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { LanguageBadge } from "@/candidates/resume-language";
import { QueryFailed } from "@/data/query-failed";
import { useListPage, useUrlPageAddress } from "@/data/use-list-page";
import { evaluationHref } from "@/evaluation/api";
import { OverallScore } from "@/evaluation/score";
import { useTechnicalDetails } from "@/support/technical-desk";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PageControls } from "@/ui/page-controls";
import {
  type InterviewStatus,
  type InterviewSummary,
  interviewActions,
  interviewKeys,
  listInterviews,
  STATUS_TONES,
  sendInvitation,
} from "./assigned-api";
import { BrowserDialog } from "./browser-dialog";
import { CancelDialog, RescheduleDialog } from "./interview-dialogs";
import { awaitsTime, InterviewWhen } from "./interview-when";
import { LanguageDialog } from "./language-dialog";
import { ApprovalBadge } from "./plan/approval-badge";
import { questionsHref } from "./plan/plan-api";
import { ResultControl } from "./result-control";

const DASH = "—";
const POLL_MS = 10_000;
/** While candidates still have to choose a time, which can take days. */
const CHOOSING_MS = 60_000;
/** Interviews that are under way: the list reads itself again while one is. */
const MOVING: ReadonlySet<InterviewStatus> = new Set(["in_progress", "interrupted", "evaluating"]);
/** Interviews that ended: their evaluation can be opened. */
const FINISHED: ReadonlySet<InterviewStatus> = new Set(["completed", "evaluating", "evaluated"]);
/** Interviews still to come: their questions can be looked at and changed (C9). */
const TO_COME: ReadonlySet<InterviewStatus> = new Set(["scheduled", "invited", "expired"]);

type AskKind = "reschedule" | "cancel" | "browser" | "language";
type Asking = { kind: AskKind; interview: InterviewSummary } | null;

/**
 * A job's interviews (PRD §24, §72; C8-26): each candidate with their email, the window, the
 * interview's status, the AI's score in words and the Result, with a menu of what may still be
 * done. Without `jobId` it lists every interview the reader reaches, with the job. `canManage`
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
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState<Asking>(null);
  const filter = jobId ? { job_id: jobId } : {};
  const page = useListPage(
    [...interviewKeys.list, filter],
    (cursor, limit) => listInterviews({ ...filter, cursor, limit }),
    {
      address: useUrlPageAddress(),
      active,
      poll: (rows) => {
        if (!active) return false;
        if (rows.some((row) => MOVING.has(row.status))) return POLL_MS;
        return rows.some((row) => row.status === "invited" && awaitsTime(row))
          ? CHOOSING_MS
          : false;
      },
    },
  );
  // The tab stays in the page while another is shown: it is brought up to date when opened again.
  // A list that is only just loading is up to date, and isn't loaded twice.
  useEffect(() => {
    if (!active) return;
    void queryClient.invalidateQueries({
      queryKey: interviewKeys.list,
      predicate: (query) => query.state.data !== undefined,
    });
  }, [active, queryClient]);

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
        </div>
      ),
    },
    ...(jobId
      ? []
      : [
          {
            id: "job",
            header: t("job"),
            className: "max-w-40 truncate xl:max-w-56",
            cell: (row: InterviewSummary) => row.job_title,
          },
        ]),
    {
      id: "window",
      header: t("window"),
      // With the job shown too, a narrow window keeps the status and the result: the score is one click
      // away, in the evaluation.
      className: jobId ? "" : "hidden xl:table-cell",
      cell: (row) => <InterviewWhen interview={row} />,
    },
    {
      id: "status",
      header: t("status"),
      cell: (row) => (
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={STATUS_TONES[row.status]}>{statuses(row.status)}</Badge>
          <ApprovalBadge interview={row} />
          <LanguageBadge language={row.language} />
        </div>
      ),
    },
    {
      id: "score",
      header: t("score"),
      className: jobId ? "min-w-36" : "hidden min-w-36 xl:table-cell",
      cell: (row) => <OverallScore of={row} />,
    },
    {
      id: "result",
      header: t("result"),
      cell: (row) =>
        row.hiring_status ? <ResultControl interview={row} onSaved={refresh} /> : DASH,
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
          footer={<PageControls {...page.controls} />}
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
      {asking?.kind === "language" ? (
        <LanguageDialog
          interview={asking.interview}
          onCancel={() => setAsking(null)}
          onSaved={() => changed(assigned("languageToast"))}
        />
      ) : null}
      {asking?.kind === "browser" ? (
        <BrowserDialog
          interview={asking.interview}
          onCancel={() => setAsking(null)}
          onSaved={() => changed(assigned("browserToast"))}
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
  onAsk: (kind: AskKind) => void;
}) {
  const t = useTranslations("interviews.table");
  const assigned = useTranslations("interviews.assigned");
  const can = canManage
    ? interviewActions(interview.status)
    : { invite: false, reschedule: false, cancel: false };
  const evaluate = canReview && FINISHED.has(interview.status);
  const questions = TO_COME.has(interview.status);
  // Before the invitation nothing has happened that could go wrong.
  const technical = canManage && interview.status !== "scheduled";
  const details = useTechnicalDetails();
  // The first invitation waits for the questions' approval, which sends it.
  const waits =
    interview.status === "scheduled" &&
    (interview.questions_approval === "waiting" || interview.questions_approval === "changed");
  if (!can.invite && !can.reschedule && !can.cancel && !evaluate && !questions && !technical) {
    return null;
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <IconButton
          label={t("actions", { name: interview.candidate.name })}
          icon={<Ellipsis aria-hidden />}
        />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {questions ? (
          <DropdownMenuItem asChild>
            <Link href={questionsHref(interview.id)}>{t("questions")}</Link>
          </DropdownMenuItem>
        ) : null}
        {evaluate ? (
          <DropdownMenuItem asChild>
            <Link href={evaluationHref({ job: interview.job_id, interview: interview.id })}>
              {t("openEvaluation")}
            </Link>
          </DropdownMenuItem>
        ) : null}
        {can.invite && !waits ? (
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
          <DropdownMenuItem onSelect={() => onAsk("language")}>
            {assigned("changeLanguage")}
          </DropdownMenuItem>
        ) : null}
        {canManage && questions ? (
          <DropdownMenuItem onSelect={() => onAsk("browser")}>
            {assigned(interview.browser ? "browserStop" : "browserAllow")}
          </DropdownMenuItem>
        ) : null}
        {technical ? (
          <DropdownMenuItem onSelect={() => details.open(interview.id)}>
            {t("technical")}
          </DropdownMenuItem>
        ) : null}
        {can.cancel ? (
          <DropdownMenuItem onSelect={() => onAsk("cancel")}>{assigned("cancel")}</DropdownMenuItem>
        ) : null}
        {interview.calendar ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>{t("calendar.title")}</DropdownMenuLabel>
            <DropdownMenuItem asChild>
              <a href={interview.calendar.google} target="_blank" rel="noreferrer">
                {t("calendar.google")}
              </a>
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <a href={interview.calendar.outlook} target="_blank" rel="noreferrer">
                {t("calendar.outlook")}
              </a>
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <a href={`/api/v1/interviews/${interview.id}/calendar.ics`}>{t("calendar.file")}</a>
            </DropdownMenuItem>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
