"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Badge, type BadgeTone, Button, EmptyState, Skeleton } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CircleAlert,
  CircleCheck,
  CornerDownRight,
  FileStack,
  History,
  LoaderCircle,
} from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { getResumeSummary, listResumes, type ResumeDocument, uploadResume } from "@/candidates/api";
import { FlagBadges } from "@/candidates/flags";
import { OpenFile } from "@/candidates/open-file";
import { keys as candidateKeys } from "@/candidates/queries";
import { LanguageBadge } from "@/candidates/resume-language";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { Figures } from "@/ui/figures";
import { FileDrop } from "@/ui/file-drop";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import { type Job, retryDocument } from "./api";
import { keys } from "./queries";

const POLL_MS = 2_000;
const PARALLEL = 3;
/** With more files than this, only the ones under way and the failed ones are listed. */
const LISTED = 20;
/** The lists behind an upload are read again this often at most, however fast files arrive. */
const REFRESH_MS = 3_000;
/** How long to wait when the server asks for fewer requests; its count starts again each minute. */
const BUSY_WAITS_MS = [5_000, 10_000, 20_000, 30_000, 30_000, 30_000];
const ACCEPT = ".pdf,.doc,.docx,.rtf,.odt,.html,.htm,.txt,.md,.jpg,.jpeg,.png,.tif,.tiff,.zip";
const FINAL = new Set(["parsed", "quarantined", "failed"]);
const ERRORS = [
  "unreadable",
  "too-many-pages",
  "no-text",
  "ai-failed",
  "ocr-failed",
  "budget-exceeded",
  "retries-exhausted",
  "image-too-large",
  "archive-too-large",
  "archive-bomb",
] as const;
/** Why a file was refused at the door, in words (anything else is shown as the API said it). */
const REJECTIONS = [
  "empty",
  "too-large",
  "unsupported-type",
  "archive-bomb",
  "unreadable",
] as const;
const TONES: Record<string, BadgeTone> = {
  parsed: "success",
  failed: "warning",
  quarantined: "danger",
};

interface Sending {
  id: string;
  name: string;
  state: "queued" | "uploading" | "sent" | "failed";
  reason?: string;
}

interface Row {
  document: ResumeDocument;
  nested: boolean;
}

/**
 * The Resumes tab (PRD §13, C8-24): how many of the job's resumes are ready, being read,
 * failed and ranked; a drop zone for files or a ZIP, sent three at a time; and the job's
 * resumes, a page at a time. Resumes uploaded here are used only for this job.
 */
export function ResumesTab({
  job,
  canUpload,
  pollMs = POLL_MS,
  busyWaitsMs = BUSY_WAITS_MS,
  active = true,
}: {
  job: Job;
  canUpload: boolean;
  pollMs?: number;
  busyWaitsMs?: readonly number[];
  /** False while the tab is kept mounted behind another: it doesn't poll then. */
  active?: boolean;
}) {
  const t = useTranslations("jobs.resumes");
  const errors = useTranslations("jobs.description.errors");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [uploads, setUploads] = useState<Sending[]>([]);
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);
  const jobId = job.id;

  const summary = useQuery({
    queryKey: [...keys.job(jobId), "resume-summary"],
    queryFn: () => getResumeSummary(jobId),
    refetchInterval: (query) => (active && (query.state.data?.reading ?? 0) > 0 ? pollMs : false),
  });
  const page = useCursorPage(
    [...candidateKeys.resumes(jobId), pageSize],
    (cursor) => listResumes(jobId, { limit: pageSize, cursor }),
    (rows) => (active && rows.some((row) => !FINAL.has(row.status)) ? pollMs : false),
  );

  // New resumes become candidates, applications and screening work: all of the job's views of
  // them are read again, and the job list's counts.
  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ["jobs", "detail", jobId] });
    void queryClient.invalidateQueries({ queryKey: keys.list });
  }
  // A thousand files would otherwise read every list a thousand times, and use up the requests
  // the server allows in a minute.
  const refreshed = useRef<ReturnType<typeof setTimeout> | null>(null);
  function refreshSoon() {
    refreshed.current ??= setTimeout(() => {
      refreshed.current = null;
      refresh();
    }, REFRESH_MS);
  }
  const sending = uploads.some(({ state }) => state === "queued" || state === "uploading");
  useEffect(() => {
    if (!sending) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [sending]);
  const retry = useMutation({
    mutationFn: (document: ResumeDocument) => retryDocument(document.id),
    onSuccess: refresh,
    onError: problems.show,
  });

  function update(id: string, changes: Partial<Sending>) {
    setUploads((previous) =>
      previous.map((upload) => (upload.id === id ? { ...upload, ...changes } : upload)),
    );
  }

  function reasonOf(error: unknown): string {
    if (!isApiProblem(error)) return t("networkFailed");
    return (REJECTIONS as readonly string[]).includes(error.code)
      ? t(`rejections.${error.code as (typeof REJECTIONS)[number]}`)
      : (error.detail ?? error.title);
  }

  /** Sends one file. A server that is busy is asked again with the same key, so that a file can
   * never arrive twice. */
  async function sendOne(file: File, key: string) {
    for (const wait of busyWaitsMs) {
      try {
        return await uploadResume(jobId, file, key);
      } catch (error) {
        if (!(isApiProblem(error) && (error.status === 429 || error.status === 503))) throw error;
      }
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
    return uploadResume(jobId, file, key);
  }

  async function send(files: File[]) {
    const queued = files.map((file) => ({
      id: crypto.randomUUID(),
      key: crypto.randomUUID(),
      file,
    }));
    setUploads((previous) => [
      ...queued.map(({ id, file }) => ({ id, name: file.name, state: "queued" as const })),
      ...previous,
    ]);
    let next = 0;
    async function worker() {
      while (next < queued.length) {
        const item = queued[next++];
        if (!item) return;
        update(item.id, { state: "uploading" });
        try {
          await sendOne(item.file, item.key);
          update(item.id, { state: "sent" });
        } catch (error) {
          update(item.id, { state: "failed", reason: reasonOf(error) });
        }
        refreshSoon();
      }
    }
    await Promise.all(Array.from({ length: Math.min(PARALLEL, queued.length) }, worker));
    refresh();
  }
  const many = uploads.length > LISTED;
  const listed = many
    ? uploads.filter(({ state }) => state === "uploading" || state === "failed")
    : uploads;

  // A ZIP's resumes follow it, indented, when they are on the same page.
  const children = new Map<string, ResumeDocument[]>();
  for (const item of page.rows) {
    if (item.parent_id) {
      children.set(item.parent_id, [...(children.get(item.parent_id) ?? []), item]);
    }
  }
  const shownParents = new Set(page.rows.map((item) => item.id));
  const rows: Row[] = page.rows
    .filter((item) => !item.parent_id || !shownParents.has(item.parent_id))
    .flatMap((document) => [
      { document, nested: false },
      ...(children.get(document.id) ?? []).map((child) => ({ document: child, nested: true })),
    ]);

  function status(document: ResumeDocument) {
    if (document.status === "failed") {
      const code = (ERRORS as readonly string[]).includes(document.error_code ?? "")
        ? (document.error_code as (typeof ERRORS)[number])
        : "unknown";
      return t("failedReason", { reason: errors(code) });
    }
    return t(`statuses.${document.status}`);
  }

  const columns: GroupedColumn<Row>[] = [
    {
      id: "candidate",
      header: t("candidate"),
      cell: ({ document }) => (
        <div className="grid gap-1">
          {document.candidate ? (
            <span className="font-medium">{document.candidate.name}</span>
          ) : (
            <span className="text-muted-foreground">{"—"}</span>
          )}
          {document.language && document.language !== "en" ? (
            <span>
              <LanguageBadge language={document.language} />
            </span>
          ) : null}
          <FlagBadges flags={document.flags} />
        </div>
      ),
    },
    {
      id: "file",
      header: t("file"),
      cell: ({ document, nested }) => {
        const entries =
          document.kind === "archive" ? (document.flags.entries as number | undefined) : undefined;
        const skipped = (document.flags.skipped as { name: string }[] | undefined) ?? [];
        return (
          <div className={nested ? "flex gap-1.5 pl-2" : "flex"}>
            {nested ? (
              <CornerDownRight
                className="mt-0.5 size-3.5 shrink-0 text-muted-foreground"
                aria-hidden
              />
            ) : null}
            <div className="grid w-full min-w-36 gap-0.5">
              {document.can_open ? (
                <OpenFile documentId={document.id}>{document.filename ?? t("file")}</OpenFile>
              ) : (
                <span className="truncate">{document.filename ?? "—"}</span>
              )}
              {entries !== undefined ? (
                <span className="text-muted-foreground text-xs">
                  {t("entries", { count: entries })}
                </span>
              ) : null}
              {skipped.length > 0 ? (
                <span className="text-muted-foreground text-xs">
                  {t("skipped", { names: skipped.map((skip) => skip.name).join(", ") })}
                </span>
              ) : null}
            </div>
          </div>
        );
      },
    },
    {
      id: "status",
      header: t("status"),
      cell: ({ document }) => (
        <div className="grid justify-items-start gap-1">
          <Badge tone={TONES[document.status] ?? "neutral"}>{status(document)}</Badge>
          {document.status === "quarantined" ? (
            <span className="text-danger text-xs">{t("quarantinedHint")}</span>
          ) : null}
        </div>
      ),
    },
    {
      id: "uploaded",
      header: t("uploaded"),
      className: "hidden whitespace-nowrap text-muted-foreground xl:table-cell",
      cell: ({ document }) =>
        format.dateTime(new Date(document.created_at), { dateStyle: "medium", timeStyle: "short" }),
    },
    {
      id: "retry",
      header: <span className="sr-only">{t("retry")}</span>,
      align: "end",
      className: "w-28",
      cell: ({ document }) =>
        canUpload && document.status === "failed" ? (
          <Button
            size="sm"
            variant="secondary"
            aria-label={t("retryNamed", { name: document.filename ?? "" })}
            disabled={retry.isPending}
            onClick={() => retry.mutate(document)}
          >
            {t("retry")}
          </Button>
        ) : null,
    },
  ];

  const figures = summary.data
    ? ([
        ["total", summary.data.resumes],
        ["ready", summary.data.ready],
        ["reading", summary.data.reading],
        ["failed", summary.data.failed],
        ["ranked", job.ranked],
      ] as const)
    : null;

  return (
    <div className="grid gap-6">
      {figures ? (
        <Figures
          label={t("figures.label")}
          items={figures.map(([key, value]) => ({ key, label: t(`figures.${key}`), value }))}
        />
      ) : summary.isError ? null : (
        <Skeleton className="h-[4.5rem] w-full" />
      )}
      {canUpload ? (
        <FileDrop
          label={t("dropZone")}
          hint={t("hint")}
          accept={ACCEPT}
          onFiles={(files) => void send(files)}
        />
      ) : (
        <p className="text-muted-foreground text-sm">{t("readOnly")}</p>
      )}
      {canUpload ? (
        <Button asChild variant="secondary" className="w-fit">
          <Link href={`/jobs/${jobId}/past-candidates`}>
            <History className="size-4" aria-hidden />
            {t("pastCandidates")}
          </Link>
        </Button>
      ) : null}
      {uploads.length > 0 ? (
        <section aria-labelledby={`uploads-${jobId}`} className="grid gap-2">
          <h2 id={`uploads-${jobId}`} className="font-semibold text-[0.9375rem]">
            {t("uploads")}
          </h2>
          {many ? (
            <p className="text-muted-foreground text-sm tabular-nums">
              {t("progress", {
                sent: uploads.filter(({ state }) => state === "sent").length,
                total: uploads.length,
                failed: uploads.filter(({ state }) => state === "failed").length,
              })}
            </p>
          ) : null}
          {listed.length > 0 ? (
            <ul
              className="surface-card max-h-64 divide-y divide-separator overflow-y-auto"
              aria-live="polite"
            >
              {listed.map((upload) => (
                <li key={upload.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                  {upload.state === "failed" ? (
                    <CircleAlert className="size-4 shrink-0 text-danger" aria-hidden />
                  ) : upload.state === "sent" ? (
                    <CircleCheck className="size-4 shrink-0 text-success" aria-hidden />
                  ) : (
                    <LoaderCircle
                      className="size-4 shrink-0 animate-spin text-muted-foreground"
                      aria-hidden
                    />
                  )}
                  <span className="min-w-0 flex-1 truncate">{upload.name}</span>
                  <span
                    className={
                      upload.state === "failed"
                        ? "text-danger text-xs"
                        : "text-muted-foreground text-xs"
                    }
                  >
                    {upload.state === "failed"
                      ? t("failedUpload", { reason: upload.reason ?? "" })
                      : t(upload.state)}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}
      {page.error && page.rows.length === 0 ? (
        <QueryFailed onRetry={page.refetch} />
      ) : (
        <GroupedTable
          caption={t("caption")}
          columns={columns}
          rows={rows}
          getRowId={({ document }) => document.id}
          loading={page.isLoading}
          empty={
            <EmptyState
              className="border-0 py-6"
              icon={<FileStack />}
              title={t("emptyTitle")}
              description={t("empty")}
            />
          }
          footer={
            <PageControls
              pageIndex={page.pageIndex}
              pageSize={pageSize}
              rowsOnPage={page.rows.length}
              total={summary.data?.files}
              hasPrevious={page.hasPrevious}
              hasNext={page.hasNext}
              onPrevious={page.previousPage}
              onNext={page.nextPage}
              onPageSize={setPageSize}
            />
          }
        />
      )}
    </div>
  );
}
