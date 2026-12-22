"use client";

import { Button, Checkbox, EmptyState, Input, Label } from "@hirevion/ui";
import { useMutation } from "@tanstack/react-query";
import { ChevronRight, CircleCheck, ListOrdered } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, type ReactNode, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { ResumePreview } from "@/candidates/resume-preview";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import {
  listUnranked,
  rankNext,
  rankResumes,
  type ScreeningSummary,
  type UnrankedApplication,
} from "./api";
import { keys } from "./keys";

const DASH = "—";
/** The most resumes one Rank takes when they are chosen one by one: what the API accepts. */
const RANK_MAX = 500;
/** How many the next Rank offers to take. */
const RANK_NEXT = 25;

/** A run of Rank: how many were queued, and where the counts stood when it began. */
export interface Run {
  queued: number;
  unranked: number;
  screened: number;
}

/**
 * The resumes not ranked yet (C8-33): nothing is ranked until someone says how many, or picks
 * resumes by hand, and presses Rank. While a run goes it shows how far it has got.
 */
export function RankChooser({
  summary,
  run,
  done,
  finished,
  canRank,
  jobId,
  onStarted,
}: {
  summary: ScreeningSummary;
  run: Run | null;
  done: number;
  finished: number | null;
  canRank: boolean;
  jobId: string;
  onStarted: (run: Run) => void;
}) {
  const t = useTranslations("screening.ranking");
  const [nothing, setNothing] = useState(false);
  const unranked = summary.unranked;
  const reading = summary.stages.uploaded ?? 0;

  const notes =
    reading > 0 ? (
      <p className="text-muted-foreground text-xs">{t("reading", { count: reading })}</p>
    ) : null;

  if (run) {
    const share = run.queued > 0 ? (done / run.queued) * 100 : 0;
    return (
      <div className="surface-card grid gap-3 px-5 py-4" aria-live="polite">
        <p className="font-medium text-sm tabular-nums">
          {t("running", { done, total: run.queued })}
        </p>
        <div
          role="progressbar"
          aria-label={t("progressLabel")}
          aria-valuemin={0}
          aria-valuemax={run.queued}
          aria-valuenow={done}
          className="h-1.5 overflow-hidden rounded-full bg-surface-muted"
        >
          <div
            className="h-full origin-left rounded-full bg-accent transition-transform duration-300 ease-out motion-reduce:transition-none"
            style={{ transform: `scaleX(${share / 100})` }}
          />
        </div>
        {notes}
      </div>
    );
  }

  const outcome =
    finished !== null ? (
      <p className="flex items-center gap-1.5 text-sm">
        <CircleCheck className="size-4 text-success" aria-hidden />
        {t("finished", { count: finished })}
      </p>
    ) : nothing ? (
      <p className="text-muted-foreground text-sm">{t("nothingQueued")}</p>
    ) : null;

  if (unranked === 0) {
    return (
      <div className="surface-card grid gap-1.5 px-5 py-4" aria-live="polite">
        {outcome}
        <p className="text-muted-foreground text-sm">
          {summary.applications === 0 ? t("noResumes") : t("allRanked")}
        </p>
        {notes}
      </div>
    );
  }

  if (!canRank) {
    return (
      <div className="surface-card grid gap-1.5 px-5 py-4">
        <p className="text-muted-foreground text-sm">{t("waitingToRank", { count: unranked })}</p>
        {notes}
      </div>
    );
  }

  return (
    <NextToRank
      jobId={jobId}
      summary={summary}
      outcome={outcome}
      notes={notes}
      onQueued={(queued, base) => {
        setNothing(queued === 0);
        if (queued > 0) {
          onStarted({ queued, unranked: base.unranked, screened: base.screened });
        }
      }}
    />
  );
}

/** "Rank the next N", "Rank all", and, for whoever wants to pick, the resumes themselves. */
function NextToRank({
  jobId,
  summary,
  outcome,
  notes,
  onQueued,
}: {
  jobId: string;
  summary: ScreeningSummary;
  outcome: ReactNode;
  notes: ReactNode;
  onQueued: (queued: number, base: ScreeningSummary) => void;
}) {
  const t = useTranslations("screening.ranking.next");
  const format = useFormatter();
  const problems = useAdminProblem();
  const id = useId();
  const unranked = summary.unranked;
  const [typed, setTyped] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const value = typed ?? String(Math.min(RANK_NEXT, unranked));
  const count = Number(value);
  const invalid = !(/^\d+$/.test(value.trim()) && count >= 1 && count <= unranked);
  const rank = useMutation({
    mutationFn: (input: { count: number; base: ScreeningSummary }) => rankNext(jobId, input.count),
    onSuccess: (queued, { base }) => {
      setTyped(null);
      onQueued(queued, base);
    },
    onError: problems.show,
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!invalid && !rank.isPending) rank.mutate({ count, base: summary });
  }
  return (
    <section aria-labelledby={`${id}-title`} className="grid gap-3">
      <div className="surface-card grid gap-3 px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <div className="grid gap-0.5">
            <h2 id={`${id}-title`} className="font-semibold text-[0.9375rem]">
              {t("title", { count: unranked })}
            </h2>
            <p className="text-muted-foreground text-xs">{t("lead")}</p>
          </div>
          <form noValidate onSubmit={submit} className="flex flex-wrap items-center gap-2">
            <Label htmlFor={`${id}-count`} className="font-normal text-sm">
              {t("label")}
            </Label>
            <Input
              id={`${id}-count`}
              type="number"
              inputMode="numeric"
              min={1}
              max={unranked}
              step={1}
              className="w-20 text-right tabular-nums"
              value={value}
              aria-invalid={invalid ? true : undefined}
              aria-describedby={invalid ? `${id}-error` : undefined}
              onChange={(event) => setTyped(event.target.value)}
            />
            <Button type="submit" disabled={invalid || rank.isPending}>
              <ListOrdered className="size-4" aria-hidden />
              {t("action")}
            </Button>
            {unranked > 1 ? (
              <Button
                variant="secondary"
                disabled={rank.isPending}
                onClick={() => rank.mutate({ count: unranked, base: summary })}
              >
                {t("all", { count: format.number(unranked) })}
              </Button>
            ) : null}
          </form>
        </div>
        {invalid ? (
          <p id={`${id}-error`} className="text-danger text-xs">
            {t("invalid", { max: format.number(unranked) })}
          </p>
        ) : null}
        <div aria-live="polite" className="grid gap-1.5 empty:hidden">
          {outcome}
          {notes}
        </div>
        <button
          type="button"
          aria-expanded={picking}
          aria-controls={picking ? `${id}-pick` : undefined}
          onClick={() => setPicking((now) => !now)}
          className="inline-flex min-h-6 items-center gap-1 justify-self-start font-medium text-accent text-sm hover:underline"
        >
          <ChevronRight className={picking ? "size-4 rotate-90" : "size-4"} aria-hidden />
          {t("pick")}
        </button>
      </div>
      {picking ? (
        <div id={`${id}-pick`}>
          <UnrankedList jobId={jobId} summary={summary} onQueued={onQueued} />
        </div>
      ) : null}
    </section>
  );
}

/** The read resumes not ranked yet, a page at a time, with a box to choose each, and Rank. */
function UnrankedList({
  jobId,
  summary,
  onQueued,
}: {
  jobId: string;
  summary: ScreeningSummary;
  onQueued: (queued: number, base: ScreeningSummary) => void;
}) {
  const t = useTranslations("screening.ranking.choose");
  const format = useFormatter();
  const problems = useAdminProblem();
  const [reading, setReading] = useState<UnrankedApplication | null>(null);
  const [chosen, setChosen] = useState<ReadonlyMap<string, string>>(new Map());
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);
  const page = useCursorPage([...keys.unranked(jobId), pageSize], (cursor) =>
    listUnranked(jobId, { cursor, limit: pageSize }),
  );
  const rank = useMutation({
    mutationFn: (input: { ids: string[]; base: ScreeningSummary }) => rankResumes(jobId, input.ids),
    onSuccess: (queued, { base }) => {
      setChosen(new Map());
      onQueued(queued, base);
    },
    onError: problems.show,
  });

  const rows = page.rows;
  const pageChosen = rows.length > 0 && rows.every((row) => chosen.has(row.id));
  const tooMany = chosen.size > RANK_MAX;
  function choose(row: UnrankedApplication, on: boolean) {
    setChosen((previous) => {
      const next = new Map(previous);
      if (on) next.set(row.id, row.candidate.name);
      else next.delete(row.id);
      return next;
    });
  }
  function choosePage(on: boolean) {
    setChosen((previous) => {
      const next = new Map(previous);
      for (const row of rows) {
        if (on) next.set(row.id, row.candidate.name);
        else next.delete(row.id);
      }
      return next;
    });
  }

  const columns: GroupedColumn<UnrankedApplication>[] = [
    {
      id: "choose",
      header: (
        <Checkbox
          aria-label={t("all")}
          checked={pageChosen}
          onCheckedChange={(checked) => choosePage(checked === true)}
        />
      ),
      className: "w-10 pr-0",
      cell: (row) => (
        <Checkbox
          aria-label={t("one", { name: row.candidate.name })}
          checked={chosen.has(row.id)}
          onCheckedChange={(checked) => choose(row, checked === true)}
        />
      ),
    },
    {
      id: "candidate",
      header: t("candidate"),
      cell: (row) => (
        <div className="grid min-w-0">
          {row.document_id ? (
            <button
              type="button"
              onClick={() => setReading(row)}
              className="min-w-0 justify-self-start text-left font-medium hover:underline focus-visible:underline"
            >
              {row.candidate.name}
              <span className="sr-only">{t("openHint")}</span>
            </button>
          ) : (
            <span className="font-medium">{row.candidate.name}</span>
          )}
          {row.candidate.headline ? (
            <span className="truncate text-muted-foreground text-xs">{row.candidate.headline}</span>
          ) : null}
        </div>
      ),
    },
    {
      id: "skills",
      header: t("skills"),
      className: "w-56",
      cell: (row) =>
        row.candidate.skills.length > 0 ? (
          <span className="block truncate text-xs">
            {row.candidate.skills.slice(0, 4).join(", ")}
          </span>
        ) : (
          <span className="text-muted-foreground">{DASH}</span>
        ),
    },
    {
      id: "uploaded",
      header: t("uploaded"),
      className: "w-32 text-muted-foreground tabular-nums",
      cell: (row) => format.dateTime(new Date(row.created_at), { dateStyle: "medium" }),
    },
  ];

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-muted-foreground text-xs">{t("lead")}</p>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => rank.mutate({ ids: [...chosen.keys()], base: summary })}
          disabled={chosen.size === 0 || tooMany || rank.isPending}
        >
          <ListOrdered className="size-4" aria-hidden />
          {t("rank", { count: chosen.size })}
        </Button>
      </div>
      {tooMany ? (
        <p role="alert" className="text-danger text-xs">
          {t("tooMany", { max: RANK_MAX })}
        </p>
      ) : null}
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
              icon={<ListOrdered />}
              title={t("emptyTitle")}
              description={t("empty")}
            />
          }
          footer={
            <PageControls
              pageIndex={page.pageIndex}
              pageSize={pageSize}
              rowsOnPage={rows.length}
              total={summary.unranked}
              hasPrevious={page.hasPrevious}
              hasNext={page.hasNext}
              onPrevious={page.previousPage}
              onNext={page.nextPage}
              onPageSize={setPageSize}
            />
          }
        />
      )}
      {reading?.document_id ? (
        <ResumePreview
          documentId={reading.document_id}
          name={reading.candidate.name}
          onClose={() => setReading(null)}
        />
      ) : null}
    </div>
  );
}
