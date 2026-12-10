"use client";

import { Badge, Button, Checkbox, EmptyState, Sheet, SheetContent, Skeleton } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, CircleCheck, ListOrdered } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { FlagBadges } from "@/candidates/flags";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { STATUS_TONES } from "@/interviews/assigned-api";
import { ScheduleDialog } from "@/interviews/schedule-dialog";
import type { JobStatus } from "@/jobs/api";
import { Figures } from "@/ui/figures";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import {
  type ApplicationScreening,
  getApplicationScreening,
  getScreeningSummary,
  listScreeningResults,
  listUnranked,
  type RankedApplication,
  rankResumes,
  type ScreeningSummary,
  type UnrankedApplication,
} from "./api";

const POLL_MS = 2_000;
const DASH = "—";
/** The factors a ranking is scored on (PRD §17), in the order the evidence shows them. */
const FACTORS = [
  "required_skills",
  "experience",
  "projects",
  "preferred_skills",
  "domain",
  "education",
  "location",
] as const;
/** The history actions that have words of their own; any other is shown as the API sent it. */
const HISTORY_ACTIONS = [
  "screened",
  "ranked",
  "shortlist",
  "reject",
  "hold",
  "review",
  "assign_recruiter",
  "assign_hiring_manager",
  "interview_invited",
  "interview_cancelled",
  "interview_completed",
  "screening_failed",
] as const;

export const keys = {
  summary: (jobId: string) => ["jobs", "detail", jobId, "screening-summary"] as const,
  results: (jobId: string) => ["jobs", "detail", jobId, "screening-results"] as const,
  application: (id: string) => ["applications", id, "screening"] as const,
  unranked: (jobId: string) => ["jobs", "detail", jobId, "unranked"] as const,
};
/** The most resumes one Rank takes: what the API accepts at once. */
const RANK_MAX = 500;

/** A run of Rank: how many were queued, and where the counts stood when it began. */
interface Run {
  queued: number;
  unranked: number;
  screened: number;
}

/** How many of a run's resumes are done: each leaves the unranked count, ranked or given up
 * on, and each ranked one adds to the ranked count; resumes read meanwhile can only hide
 * progress, never invent it. */
function progress(run: Run, now: ScreeningSummary): number {
  const done = Math.max(run.unranked - now.unranked, now.screened - run.screened, 0);
  return Math.min(done, run.queued);
}

/** Each line once: one resume line can back several skills, and the AI can repeat itself. */
function unique(items: readonly string[]): string[] {
  return [...new Set(items)];
}

const required = (row: RankedApplication) => {
  const matched = row.skill_match.matched_required;
  const missing = row.skill_match.missing_required;
  return {
    matched: Array.isArray(matched) ? (matched as string[]) : null,
    missing: Array.isArray(missing) ? (missing as string[]) : [],
  };
};

/**
 * A job's Ranking tab (PRD §16–18, C8-25): rank a number of the job's read resumes, follow the
 * run, read the ranked candidates a page at a time with their evidence, and schedule
 * interviews for those chosen. `canRank` is `candidates.manage`; `canSchedule` is
 * `interviews.manage`; `canOpenJob` is `jobs.create`, so a draft job is opened as the interviews
 * are scheduled. The API checks each again.
 */
export function RankingTab({
  jobId,
  jobStatus = "open",
  canOpenJob = false,
  canRank,
  canSchedule,
  pollMs = POLL_MS,
  active = true,
}: {
  jobId: string;
  jobStatus?: JobStatus;
  canOpenJob?: boolean;
  canRank: boolean;
  canSchedule: boolean;
  pollMs?: number;
  /** False while the tab is kept mounted behind another: it doesn't poll then. */
  active?: boolean;
}) {
  const t = useTranslations("screening.ranking");
  const statuses = useTranslations("interviews.assigned.statuses");
  const queryClient = useQueryClient();
  const [run, setRun] = useState<Run | null>(null);
  const [finished, setFinished] = useState<number | null>(null);
  const [selected, setSelected] = useState<ReadonlyMap<string, string>>(new Map());
  const [open, setOpen] = useState<RankedApplication | null>(null);
  const [scheduling, setScheduling] = useState<ReadonlyMap<string, string> | null>(null);
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);

  const summary = useQuery({
    queryKey: keys.summary(jobId),
    queryFn: () => getScreeningSummary(jobId),
    refetchInterval: run && active ? pollMs : false,
  });
  const page = useCursorPage([...keys.results(jobId), pageSize], (cursor) =>
    listScreeningResults(jobId, { cursor, limit: pageSize }),
  );
  const current = summary.data;
  const done = run && current ? progress(run, current) : 0;

  // Each new reading during a run reads the ranked list again, and the run ends once every
  // resume it took is done.
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new reading of the summary (`dataUpdatedAt`) is what triggers the check
  useEffect(() => {
    if (!run || !current) return;
    void queryClient.invalidateQueries({ queryKey: keys.results(jobId) });
    if (done >= run.queued) {
      void queryClient.invalidateQueries({ queryKey: keys.unranked(jobId) });
      setRun(null);
      setFinished(run.queued);
      void queryClient.invalidateQueries({ queryKey: ["jobs", "detail", jobId], exact: true });
      void queryClient.invalidateQueries({ queryKey: ["jobs", "list"] });
    }
  }, [summary.dataUpdatedAt, run, done]);

  const rows = page.rows;
  const pageSelected = rows.length > 0 && rows.every((row) => selected.has(row.application_id));
  function toggle(row: RankedApplication, on: boolean) {
    setSelected((previous) => {
      const next = new Map(previous);
      if (on) next.set(row.application_id, row.candidate.name);
      else next.delete(row.application_id);
      return next;
    });
  }
  function togglePage(on: boolean) {
    setSelected((previous) => {
      const next = new Map(previous);
      for (const row of rows) {
        if (on) next.set(row.application_id, row.candidate.name);
        else next.delete(row.application_id);
      }
      return next;
    });
  }

  const columns: GroupedColumn<RankedApplication>[] = [
    ...(canSchedule
      ? [
          {
            id: "select",
            header: (
              <Checkbox
                aria-label={t("selectAll")}
                checked={pageSelected}
                onCheckedChange={(checked) => togglePage(checked === true)}
              />
            ),
            className: "w-10 pr-0",
            cell: (row: RankedApplication) => (
              <Checkbox
                aria-label={t("select", { name: row.candidate.name })}
                checked={selected.has(row.application_id)}
                onCheckedChange={(checked) => toggle(row, checked === true)}
              />
            ),
          },
        ]
      : []),
    {
      id: "rank",
      header: t("rank"),
      className: "w-14 tabular-nums text-muted-foreground",
      cell: (row) => row.rank ?? DASH,
    },
    {
      id: "candidate",
      header: t("candidate"),
      cell: (row) => (
        <div className="grid min-w-0 gap-1">
          <button
            type="button"
            onClick={() => setOpen(row)}
            className="grid min-w-0 text-left hover:underline focus-visible:underline"
          >
            <span className="truncate font-medium">{row.candidate.name}</span>
            {row.candidate.headline ? (
              <span className="truncate text-muted-foreground text-xs">
                {row.candidate.headline}
              </span>
            ) : null}
            <span className="sr-only">{t("openHint")}</span>
          </button>
          {row.knockouts.length > 0 || row.blind === false || hasFlags(row) ? (
            <div className="flex flex-wrap gap-1">
              {row.knockouts.length > 0 ? <Badge tone="warning">{t("knockout")}</Badge> : null}
              {row.blind === false ? <Badge tone="warning">{t("notBlindBadge")}</Badge> : null}
              <FlagBadges flags={row.candidate.flags} />
            </div>
          ) : null}
        </div>
      ),
    },
    {
      id: "score",
      header: t("score"),
      className: "w-20",
      cell: (row) => (
        <Badge tone={(row.score ?? 0) >= 75 ? "success" : "neutral"}>
          <span className="tabular-nums">{row.score ?? "—"}</span>
        </Badge>
      ),
    },
    {
      id: "skills",
      header: t("skills"),
      className: "w-48",
      cell: (row) => {
        const { matched, missing } = required(row);
        if (!matched) return <span className="text-muted-foreground">{DASH}</span>;
        return (
          <div className="grid min-w-0 gap-0.5">
            <span className="tabular-nums">
              {t("skillsOf", { matched: matched.length, total: matched.length + missing.length })}
            </span>
            {missing.length > 0 ? (
              <span className="truncate text-danger text-xs">
                {t("missing", { skills: missing.join(", ") })}
              </span>
            ) : null}
          </div>
        );
      },
    },
    {
      id: "interview",
      header: t("interview"),
      className: "w-32",
      cell: (row) =>
        row.interview_status ? (
          <Badge tone={STATUS_TONES[row.interview_status]}>{statuses(row.interview_status)}</Badge>
        ) : (
          <span className="text-muted-foreground text-xs">{t("notScheduled")}</span>
        ),
    },
  ];

  return (
    <div className="grid gap-6">
      {current ? (
        <Figures
          label={t("figures.label")}
          items={[
            { key: "resumes", label: t("figures.resumes"), value: current.applications },
            { key: "ranked", label: t("figures.ranked"), value: current.screened },
            { key: "unranked", label: t("figures.unranked"), value: current.unranked },
          ]}
        />
      ) : summary.isError ? (
        <QueryFailed onRetry={() => void summary.refetch()} />
      ) : (
        <Skeleton className="h-[4.5rem] w-full" />
      )}

      {current ? (
        <RankChooser
          summary={current}
          run={run}
          done={done}
          finished={finished}
          canRank={canRank}
          jobId={jobId}
          onStarted={(started) => {
            setFinished(null);
            setRun(started);
          }}
        />
      ) : null}

      {canSchedule && selected.size > 0 ? (
        <section
          aria-label={t("selected", { count: selected.size })}
          className="surface-card flex flex-wrap items-center justify-between gap-3 px-4 py-2.5"
        >
          <span className="font-medium text-sm tabular-nums">
            {t("selected", { count: selected.size })}
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" onClick={() => setSelected(new Map())}>
              {t("clear")}
            </Button>
            <Button size="sm" onClick={() => setScheduling(new Map(selected))}>
              <CalendarPlus className="size-4" aria-hidden />
              {t("schedule")}
            </Button>
          </div>
        </section>
      ) : null}

      <div className="grid gap-0.5">
        <h2 className="font-semibold text-[0.9375rem]">{t("rankedTitle")}</h2>
        <p className="text-muted-foreground text-xs">{t("rankedLead")}</p>
      </div>
      {page.error && rows.length === 0 ? (
        <QueryFailed onRetry={page.refetch} />
      ) : (
        <GroupedTable
          caption={t("caption")}
          columns={columns}
          rows={rows}
          getRowId={(row) => row.application_id}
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
              total={current?.screened}
              hasPrevious={page.hasPrevious}
              hasNext={page.hasNext}
              onPrevious={page.previousPage}
              onNext={page.nextPage}
              onPageSize={setPageSize}
            />
          }
        />
      )}

      {open ? (
        <EvidenceSheet
          application={open}
          canSchedule={canSchedule}
          onSchedule={() => {
            setScheduling(new Map([[open.application_id, open.candidate.name]]));
            setOpen(null);
          }}
          onClose={() => setOpen(null)}
        />
      ) : null}
      {scheduling ? (
        <ScheduleDialog
          applicationIds={[...scheduling.keys()]}
          names={Object.fromEntries(scheduling)}
          job={{ id: jobId, status: jobStatus, canOpen: canOpenJob }}
          onCancel={() => setScheduling(null)}
          onDone={() => {
            setScheduling(null);
            setSelected(new Map());
            void queryClient.invalidateQueries({ queryKey: keys.results(jobId) });
          }}
        />
      ) : null}
    </div>
  );
}

function hasFlags(row: RankedApplication): boolean {
  return Object.values(row.candidate.flags ?? {}).some(Boolean);
}

/**
 * The resumes not ranked yet (C8-33): nothing is ranked until someone chooses resumes here and
 * presses Rank. While a run goes it shows how far it has got.
 */
function RankChooser({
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
    <UnrankedList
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

/** The read resumes not ranked yet, a page at a time, with a box to choose each, and Rank. */
function UnrankedList({
  jobId,
  summary,
  outcome,
  notes,
  onQueued,
}: {
  jobId: string;
  summary: ScreeningSummary;
  outcome: React.ReactNode;
  notes: React.ReactNode;
  onQueued: (queued: number, base: ScreeningSummary) => void;
}) {
  const t = useTranslations("screening.ranking.choose");
  const format = useFormatter();
  const problems = useAdminProblem();
  const headingId = useId();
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
          <span className="truncate font-medium">{row.candidate.name}</span>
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
    <section aria-labelledby={headingId} className="grid gap-3" aria-live="polite">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="grid gap-0.5">
          <h2 id={headingId} className="font-semibold text-[0.9375rem]">
            {t("title", { count: summary.unranked })}
          </h2>
          <p className="text-muted-foreground text-xs">{t("lead")}</p>
        </div>
        <Button
          onClick={() => rank.mutate({ ids: [...chosen.keys()], base: summary })}
          disabled={chosen.size === 0 || tooMany || rank.isPending}
        >
          <ListOrdered className="size-4" aria-hidden />
          {t("rank", { count: chosen.size })}
        </Button>
      </div>
      {outcome}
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
      {notes}
    </section>
  );
}

/** What happened to the candidate, in words: each stage change, who gave a reason, and whether
 * it went against the ranking. */
function History({ entries }: { entries: ApplicationScreening["history"] }) {
  const t = useTranslations("screening");
  const stages = useTranslations("candidates.stages");
  if (entries.length === 0) return null;
  const stage = (value: string | null) =>
    value ? stages(value as RankedApplication["stage"]) : "—";
  return (
    <section className="grid gap-1">
      <h3 className="font-medium">{t("evidence.history")}</h3>
      <ul className="grid gap-1 text-xs">
        {entries.map((entry) => (
          <li key={`${entry.created_at}-${entry.action}`}>
            {t("evidence.historyEntry", {
              action: (HISTORY_ACTIONS as readonly string[]).includes(entry.action)
                ? t(`evidence.historyActions.${entry.action as (typeof HISTORY_ACTIONS)[number]}`)
                : entry.action,
              from: stage(entry.from_stage),
              to: stage(entry.to_stage),
            })}
            {entry.override ? ` (${t("evidence.override")})` : null}
            {entry.reason ? ` — ${entry.reason}` : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

function EvidenceSheet({
  application,
  canSchedule,
  onSchedule,
  onClose,
}: {
  application: RankedApplication;
  canSchedule: boolean;
  onSchedule: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("screening");
  const detail = useQuery({
    queryKey: keys.application(application.application_id),
    queryFn: () => getApplicationScreening(application.application_id),
  });
  const name = application.candidate.name;
  const result = detail.data?.result;
  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent
        className="w-[min(36rem,100vw)]"
        title={
          application.rank
            ? t("evidence.title", { name, rank: application.rank })
            : t("evidence.titleUnranked", { name })
        }
        closeLabel={t("evidence.close")}
        footer={
          canSchedule ? (
            <div className="flex justify-end">
              <Button onClick={onSchedule}>
                <CalendarPlus className="size-4" aria-hidden />
                {t("ranking.scheduleOne")}
              </Button>
            </div>
          ) : undefined
        }
      >
        {detail.isPending ? (
          <Skeleton className="h-64 w-full" />
        ) : detail.isError ? (
          <QueryFailed onRetry={() => void detail.refetch()} />
        ) : !result ? (
          <div className="grid gap-4 text-sm">
            <p>{t("evidence.noResult")}</p>
            <History entries={detail.data?.history ?? []} />
          </div>
        ) : (
          <div className="grid gap-5 text-sm">
            <ul className="grid gap-4">
              {FACTORS.map((factor) => {
                const item = result.factors[factor] as
                  | {
                      score: number;
                      evidence?: string[];
                      supported?: boolean;
                      matched?: string[];
                      missing?: string[];
                    }
                  | undefined;
                if (!item) return null;
                return (
                  <li key={factor} className="grid gap-1.5">
                    <span className="font-medium">
                      {t("evidence.factor", { name: t(`factors.${factor}`), score: item.score })}
                    </span>
                    {/* The score is in the words above; the bar only shows it. */}
                    <div
                      aria-hidden
                      className="h-1.5 overflow-hidden rounded-full bg-surface-muted"
                    >
                      <div
                        className="h-full rounded-full bg-accent"
                        style={{ width: `${Math.max(0, Math.min(100, item.score))}%` }}
                      />
                    </div>
                    {item.supported === false ? (
                      <span className="text-warning text-xs">{t("evidence.unsupported")}</span>
                    ) : null}
                    {item.matched && item.matched.length > 0 ? (
                      <span className="text-xs">
                        {t("evidence.matched", { skills: item.matched.join(", ") })}
                      </span>
                    ) : null}
                    {item.missing && item.missing.length > 0 ? (
                      <span className="text-danger text-xs">
                        {t("evidence.missing", { skills: item.missing.join(", ") })}
                      </span>
                    ) : null}
                    {unique(item.evidence ?? []).map((quote) => (
                      <span key={quote} className="text-muted-foreground text-xs">
                        {t("evidence.quote", { quote })}
                      </span>
                    ))}
                  </li>
                );
              })}
            </ul>
            {(
              [
                ["strengths", result.strengths],
                ["concerns", result.concerns],
                ["missingRequirements", result.missing],
                ["knockouts", result.knockouts],
              ] as const
            ).map(([title, items]) =>
              items.length > 0 ? (
                <section key={title} className="grid gap-1">
                  <h3 className="font-medium">{t(`evidence.${title}`)}</h3>
                  <ul className="list-disc pl-5">
                    {unique(items).map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </section>
              ) : null,
            )}
            <History entries={detail.data?.history ?? []} />
            {result.semantic_similarity != null ? (
              <p className="text-muted-foreground text-xs">
                {t("evidence.similarity", { value: result.semantic_similarity.toFixed(2) })}
              </p>
            ) : null}
            {result.blind != null ? (
              <p className="text-muted-foreground text-xs">
                {result.blind ? t("evidence.blind") : t("evidence.notBlind")}
              </p>
            ) : null}
            <p className="text-muted-foreground text-xs">
              {t("evidence.model", { model: result.model, prompt: result.prompt_version })}
            </p>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
