"use client";

import {
  Badge,
  type BadgeTone,
  Button,
  Dialog,
  DialogContent,
  EmptyState,
  Label,
  NativeSelect,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Inbox } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { dataExportHref, eraseCandidate } from "@/admin/retention/api";
import { useStepUp } from "@/admin/step-up";
import { QueryFailed } from "@/data/query-failed";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import {
  type CandidateRequest,
  listCandidateRequests,
  REQUEST_STATUSES,
  type RequestStatus,
  requestKeys,
  updateCandidateRequest,
} from "./requests-api";

/** Candidates' requests from the portal (master plan §6.3; ADR-0022), for recruiters to act on:
 * each moves from received, through in progress, to resolved or declined, with a reply. Back since
 * ADR-0126: a request someone made must reach somebody. */

const TONES: Record<RequestStatus, BadgeTone> = {
  open: "info",
  in_progress: "warning",
  resolved: "success",
  declined: "neutral",
};
const DETAIL_KEYS = [
  "preferred",
  "kinds",
  "purposes",
  "nominee_name",
  "nominee_email",
  "relationship",
  "field",
] as const;
const CLOSED = new Set<RequestStatus>(["resolved", "declined"]);
const EVERY = "";

function detailText(value: unknown): string {
  return Array.isArray(value) ? value.map(String).join(", ") : String(value);
}

export function CandidateRequests({
  canManage,
  canErase = false,
}: {
  canManage: boolean;
  /** `admin.retention.manage`: carry out a data-erasure request. */
  canErase?: boolean;
}) {
  const t = useTranslations("candidateRequests");
  const portal = useTranslations("portal.requests");
  const format = useFormatter();
  const id = useId();
  const [status, setStatus] = useState<RequestStatus | null>("open");
  const [editing, setEditing] = useState<CandidateRequest | null>(null);
  const [erasing, setErasing] = useState<CandidateRequest | null>(null);
  const query = useInfiniteQuery({
    queryKey: requestKeys.list(status),
    queryFn: ({ pageParam }) => listCandidateRequests(status, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
  const rows = query.data?.pages.flatMap((page) => page.items) ?? [];

  const columns: GroupedColumn<CandidateRequest>[] = [
    {
      id: "candidate",
      header: t("columns.candidate"),
      cell: (row) => (
        <div className="grid gap-0.5">
          <span className="font-medium">{row.candidate_name}</span>
          <span className="text-muted-foreground text-xs">{row.reference}</span>
        </div>
      ),
    },
    {
      id: "kind",
      header: t("columns.kind"),
      cell: (row) => (
        <div className="grid gap-0.5">
          <span>{portal(`kinds.${row.kind}`)}</span>
          {row.interview_reference ? (
            <span className="text-muted-foreground text-xs">
              {t("about", { reference: row.interview_reference })}
            </span>
          ) : null}
        </div>
      ),
    },
    {
      id: "received",
      header: t("columns.received"),
      className: "hidden sm:table-cell",
      cell: (row) =>
        format.dateTime(new Date(row.created_at), { dateStyle: "medium", timeStyle: "short" }),
    },
    {
      id: "status",
      header: t("columns.status"),
      cell: (row) => <Badge tone={TONES[row.status]}>{portal(`status.${row.status}`)}</Badge>,
    },
  ];
  if (canManage || canErase) {
    columns.push({
      id: "actions",
      header: <span className="sr-only">{t("columns.actions")}</span>,
      align: "end",
      cell: (row) =>
        CLOSED.has(row.status) ? null : (
          <div className="flex flex-wrap justify-end gap-2">
            {canManage && row.kind === "data_access" ? (
              <a
                href={dataExportHref(row.candidate_id)}
                download
                className="inline-flex h-8 items-center rounded-md px-3 font-medium text-accent text-sm hover:bg-accent-subtle"
                aria-label={t("exportData", { reference: row.reference })}
              >
                {t("exportDataShort")}
              </a>
            ) : null}
            {row.kind === "data_erasure" && canErase ? (
              <Button
                size="sm"
                variant="secondary"
                aria-label={t("eraseData", { reference: row.reference })}
                onClick={() => setErasing(row)}
              >
                {t("eraseDataShort")}
              </Button>
            ) : null}
            {canManage ? (
              <Button
                size="sm"
                variant="secondary"
                aria-label={t("update", { reference: row.reference })}
                onClick={() => setEditing(row)}
              >
                {t("updateShort")}
              </Button>
            ) : null}
          </div>
        ),
    });
  }

  return (
    <div className="grid gap-4">
      <p className="max-w-2xl text-muted-foreground text-sm">{t("intro")}</p>
      <div className="grid max-w-xs gap-1.5">
        <Label htmlFor={`${id}-status`}>{t("statusFilter")}</Label>
        <NativeSelect
          id={`${id}-status`}
          value={status ?? EVERY}
          onChange={(event) => setStatus((event.target.value || null) as RequestStatus | null)}
          options={[
            ...REQUEST_STATUSES.map((value) => ({ value, label: portal(`status.${value}`) })),
            { value: EVERY, label: t("allStatuses") },
          ]}
        />
      </div>
      {query.isError ? (
        <QueryFailed onRetry={() => void query.refetch()} />
      ) : (
        <GroupedTable
          caption={t("caption")}
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          loading={query.isPending}
          empty={
            <EmptyState
              icon={<Inbox />}
              title={status === null ? t("empty") : t("emptyFiltered")}
              description={t("emptyHint")}
            />
          }
        />
      )}
      {query.hasNextPage ? (
        <div>
          <Button
            variant="secondary"
            disabled={query.isFetchingNextPage}
            onClick={() => void query.fetchNextPage()}
          >
            {t("more")}
          </Button>
        </div>
      ) : null}
      {editing ? (
        <UpdateDialog request={editing} canErase={canErase} onClose={() => setEditing(null)} />
      ) : null}
      {erasing ? <EraseDialog request={erasing} onClose={() => setErasing(null)} /> : null}
    </div>
  );
}

function UpdateDialog({
  request,
  canErase,
  onClose,
}: {
  request: CandidateRequest;
  canErase: boolean;
  onClose: () => void;
}) {
  const t = useTranslations("candidateRequests");
  const portal = useTranslations("portal.requests");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [status, setStatus] = useState<"in_progress" | "resolved" | "declined">(
    request.status === "open" ? "in_progress" : "resolved",
  );
  const [response, setResponse] = useState(request.response ?? "");
  const [tried, setTried] = useState(false);
  // Turning someone down without a word leaves them with nothing to go on.
  const silent = status === "declined" && response.trim() === "";
  const save = useMutation({
    mutationFn: () =>
      updateCandidateRequest(request.id, { status, response: response.trim() || null }),
    onSuccess: () => {
      toast.success(t("saved"), {});
      void queryClient.invalidateQueries({ queryKey: requestKeys.all });
      onClose();
    },
    onError: problems.show,
  });
  return (
    <Dialog open onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent
        title={t("dialogTitle")}
        description={[
          request.reference,
          request.candidate_name,
          portal(`kinds.${request.kind}`),
        ].join(" · ")}
        closeLabel={t("cancel")}
      >
        <form
          method="post"
          noValidate
          className="grid gap-4 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            setTried(true);
            if (!silent) save.mutate();
          }}
        >
          {request.message ? (
            <div className="grid gap-1">
              <p className="font-medium">{t("message")}</p>
              <p className="whitespace-pre-wrap">{request.message}</p>
            </div>
          ) : null}
          <dl className="grid gap-x-4 gap-y-1 empty:hidden sm:grid-cols-[max-content_1fr]">
            {DETAIL_KEYS.filter((key) => request.details[key] !== undefined).map((key) => (
              <div key={key} className="contents">
                <dt className="text-muted-foreground">{t(`details.${key}`)}</dt>
                <dd>{detailText(request.details[key])}</dd>
              </div>
            ))}
          </dl>
          <p className="text-muted-foreground empty:hidden">
            {request.kind === "accommodation"
              ? t("adjustmentsOnInterview")
              : request.kind === "reschedule"
                ? t("rescheduleOnJob")
                : request.kind === "data_erasure" && !canErase
                  ? t("erasureByAdmin")
                  : null}
          </p>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-status`}>{t("newStatus")}</Label>
            <NativeSelect
              id={`${id}-status`}
              value={status}
              onChange={(event) => setStatus(event.target.value as typeof status)}
              options={(["in_progress", "resolved", "declined"] as const).map((value) => ({
                value,
                label: portal(`status.${value}`),
              }))}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-response`}>{t("response")}</Label>
            <Textarea
              id={`${id}-response`}
              value={response}
              maxLength={4000}
              aria-invalid={tried && silent ? true : undefined}
              aria-describedby={`${id}-response-hint`}
              onChange={(event) => setResponse(event.target.value)}
            />
            <p
              id={`${id}-response-hint`}
              className={tried && silent ? "text-danger text-xs" : "text-muted-foreground text-xs"}
            >
              {tried && silent ? t("sayWhy") : t("responseHint")}
            </p>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {t("save")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** A data-erasure request, carried out (D5-1): everything about the candidate is deleted. */
function EraseDialog({ request, onClose }: { request: CandidateRequest; onClose: () => void }) {
  const t = useTranslations("candidateRequests.erase");
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const id = useId();
  const [sure, setSure] = useState(false);
  const erase = useMutation({
    mutationFn: () => withStepUp(() => eraseCandidate(request.candidate_id)),
    onSuccess: () => {
      toast.success(t("done", { name: request.candidate_name }), {});
      void queryClient.invalidateQueries({ queryKey: requestKeys.all });
      onClose();
    },
    onError: problems.show,
  });
  return (
    <Dialog open onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent
        title={t("title", { name: request.candidate_name })}
        description={t("lead")}
        closeLabel={t("cancel")}
      >
        <p className="text-muted-foreground text-sm">{t("holds")}</p>
        <label htmlFor={`${id}-sure`} className="flex items-start gap-2 text-sm">
          <input
            id={`${id}-sure`}
            type="checkbox"
            className="mt-0.5 size-4"
            checked={sure}
            onChange={(event) => setSure(event.target.checked)}
          />
          {t("confirm")}
        </label>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button
            variant="danger"
            disabled={!sure || erase.isPending}
            onClick={() => erase.mutate()}
          >
            {t("action")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
