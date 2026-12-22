"use client";

import {
  Badge,
  Button,
  Checkbox,
  cn,
  EmptyState,
  Label,
  NativeSelect,
  Skeleton,
  Switch,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, CircleCheck, ListOrdered } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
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
  type Bucket,
  getScreeningSummary,
  listScreeningResults,
  listUnranked,
  type MatchCategory,
  type RankedApplication,
  type ResultSort,
  rankResumes,
  type ScreeningSummary,
  type UnrankedApplication,
} from "./api";
import { CATEGORY_TONES, ELIGIBILITY_TONES, EvaluationSheet } from "./evaluation-sheet";
import { keys } from "./keys";

const POLL_MS = 2_000;
const DASH = "—";
/** The most resumes one Rank takes: what the API accepts at once. */
const RANK_MAX = 500;
/** The lists a ranking falls into (C8-39), in the order the ranking puts them. */
const BUCKETS = ["eligible", "review", "not_eligible"] as const satisfies readonly Bucket[];
const CATEGORIES = [
  "strong",
  "good",
  "partial",
  "limited",
  "review",
] as const satisfies readonly MatchCategory[];
/** The orders of the sort menu, each highest first; the first is the ranking itself. */
const SORTS = [
  "rank",
  "score",
  "must_have",
  "relevant_experience",
  "responsibilities",
  "required_coverage",
] as const satisfies readonly ResultSort[];

/** What the ranked list shows. It lives in the URL, so a link or a reload opens the same view. */
interface View {
  bucket: Bucket | null;
  order: ResultSort;
  suggested: boolean;
  candidate: string | null;
}
const VIEW_KEYS = ["bucket", "order", "suggested", "candidate"] as const;

function readView(search: URLSearchParams): View {
  const bucket = search.get("bucket") ?? "";
  const order = search.get("order") ?? "";
  return {
    bucket: (BUCKETS as readonly string[]).includes(bucket) ? (bucket as Bucket) : null,
    order: (SORTS as readonly string[]).includes(order) ? (order as ResultSort) : "rank",
    suggested: search.get("suggested") === "1",
    candidate: search.get("candidate") || null,
  };
}

/** The view, read from the URL and written back on each change. A change replaces the history
 * entry, so Back still leaves the page; a new URL (a link followed) is read again. */
function useRankingView() {
  const search = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const url = VIEW_KEYS.map((key) => search.get(key) ?? "").join("|");
  const [view, setView] = useState<View>(() => readView(new URLSearchParams(search.toString())));
  const [read, setRead] = useState(url);
  if (read !== url) {
    setRead(url);
    setView(readView(new URLSearchParams(search.toString())));
  }
  const change = (next: Partial<View>) => {
    const merged = { ...view, ...next };
    setView(merged);
    const query = new URLSearchParams(search.toString());
    const put = (key: (typeof VIEW_KEYS)[number], value: string | null) => {
      if (value) query.set(key, value);
      else query.delete(key);
    };
    put("bucket", merged.bucket);
    put("order", merged.order === "rank" ? null : merged.order);
    put("suggested", merged.suggested ? "1" : null);
    put("candidate", merged.candidate);
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  };
  return [view, change] as const;
}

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

/** A result scored before C8-39: its required skills as the v1 skill match counted them. */
const required = (row: RankedApplication) => {
  const matched = row.skill_match.matched_required;
  const missing = row.skill_match.missing_required;
  return {
    matched: Array.isArray(matched) ? (matched as string[]) : null,
    missing: Array.isArray(missing) ? (missing as string[]) : [],
  };
};

/**
 * A job's Ranking tab (PRD §16–18, C8-25, C8-40): rank a number of the job's read resumes,
 * follow the run, and read the ranked candidates a page at a time: eligible first, then those
 * to review, then those not eligible, or one of those lists alone, in the order chosen. Each
 * opens its evaluation; those chosen get interviews. `canRank` is `candidates.manage` (it also
 * decides and verifies in the evaluation); `canSchedule` is `interviews.manage`; `canOpenJob`
 * is `jobs.create`, so a draft job is opened as the interviews are scheduled. The API checks
 * each again.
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
  const format = useFormatter();
  const queryClient = useQueryClient();
  const rankedId = useId();
  const categoriesId = useId();
  const sortId = useId();
  const suggestedId = useId();
  const [view, change] = useRankingView();
  const [run, setRun] = useState<Run | null>(null);
  const [finished, setFinished] = useState<number | null>(null);
  const [selected, setSelected] = useState<ReadonlyMap<string, string>>(new Map());
  const [scheduling, setScheduling] = useState<ReadonlyMap<string, string> | null>(null);
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);

  const summary = useQuery({
    queryKey: keys.summary(jobId),
    queryFn: () => getScreeningSummary(jobId),
    refetchInterval: run && active ? pollMs : false,
  });
  const filter = {
    bucket: view.bucket ?? undefined,
    sort: view.order === "rank" ? undefined : view.order,
    suggested: view.suggested || undefined,
  };
  const page = useCursorPage([...keys.results(jobId), pageSize, filter], (cursor) =>
    listScreeningResults(jobId, { ...filter, cursor, limit: pageSize }),
  );
  const current = summary.data;
  const done = run && current ? progress(run, current) : 0;
  const filtered = view.bucket !== null || view.suggested;
  // How many the list shown holds: the suggested shortlist is eligible by definition.
  const total = !current
    ? undefined
    : view.suggested
      ? view.bucket === null || view.bucket === "eligible"
        ? current.suggested
        : 0
      : view.bucket
        ? (current.buckets?.[view.bucket] ?? 0)
        : current.screened;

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
  // Years to one decimal, as a number: the messages choose "yr" or "yrs" by it.
  const years = (months: number) => Math.round((months / 12) * 10) / 10;
  const dash = <span className="text-muted-foreground">{DASH}</span>;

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
            onClick={() => change({ candidate: row.application_id })}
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
          {row.suggested || flagged(row) || row.blind === false || hasFlags(row) ? (
            <div className="flex flex-wrap gap-1">
              {row.suggested ? <Badge tone="success">{t("suggestedBadge")}</Badge> : null}
              {flagged(row) ? <Badge tone="warning">{t("knockout")}</Badge> : null}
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
      className: "w-32",
      cell: (row) =>
        row.scoring_version === 2 ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="min-w-6 font-medium tabular-nums">{row.score ?? DASH}</span>
            {row.match_category ? (
              <Badge tone={CATEGORY_TONES[row.match_category]}>
                {t(`categories.${row.match_category}`)}
              </Badge>
            ) : null}
          </div>
        ) : (
          <Badge tone={(row.score ?? 0) >= 75 ? "success" : "neutral"}>
            <span className="tabular-nums">{row.score ?? DASH}</span>
          </Badge>
        ),
    },
    {
      id: "eligibility",
      header: t("eligibility"),
      className: "w-32",
      cell: (row) =>
        row.eligibility ? (
          <Badge tone={ELIGIBILITY_TONES[row.eligibility]}>
            {t(`eligibilityStatus.${row.eligibility}`)}
          </Badge>
        ) : (
          dash
        ),
    },
    {
      id: "experience",
      header: t("experience"),
      className: "hidden w-32 xl:table-cell",
      cell: (row) =>
        row.total_months != null ? (
          <div className="grid gap-0.5 tabular-nums">
            <span>{t("relevantYears", { years: years(row.relevant_months ?? 0) })}</span>
            <span className="text-muted-foreground text-xs">
              {t("totalYears", { years: years(row.total_months) })}
            </span>
          </div>
        ) : (
          dash
        ),
    },
    {
      id: "skills",
      header: t("skills"),
      className: "w-56",
      cell: (row) => {
        if (row.scoring_version === 2) {
          const shown = row.top_skills ?? [];
          const gaps = row.gaps ?? [];
          if (shown.length === 0 && gaps.length === 0) return dash;
          return (
            <div className="grid min-w-0 gap-0.5 text-xs">
              {shown.length > 0 ? (
                <span className="line-clamp-2">{t("topSkills", { skills: shown.join(", ") })}</span>
              ) : null}
              {gaps.length > 0 ? (
                <span className="line-clamp-2 text-danger">
                  {t("gaps", { skills: gaps.join(", ") })}
                </span>
              ) : null}
            </div>
          );
        }
        const { matched, missing } = required(row);
        if (!matched) return dash;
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

  const opened = view.candidate
    ? rows.find((row) => row.application_id === view.candidate)
    : undefined;
  const spread = current ? CATEGORIES.filter((name) => (current.categories?.[name] ?? 0) > 0) : [];

  return (
    <div className="grid gap-6">
      {current ? (
        <div className="grid gap-3">
          <Figures
            label={t("figures.label")}
            items={[
              { key: "resumes", label: t("figures.resumes"), value: current.applications },
              { key: "ranked", label: t("figures.ranked"), value: current.screened },
              {
                key: "eligible",
                label: t("figures.eligible"),
                value: current.buckets?.eligible ?? 0,
              },
              { key: "review", label: t("figures.review"), value: current.buckets?.review ?? 0 },
              {
                key: "notEligible",
                label: t("figures.notEligible"),
                value: current.buckets?.not_eligible ?? 0,
              },
              {
                key: "shortlisted",
                label: t("figures.shortlisted"),
                value: current.stages.shortlisted ?? 0,
              },
            ]}
          />
          {spread.length > 0 ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <span id={categoriesId} className="text-muted-foreground text-xs">
                {t("categoriesLabel")}
              </span>
              <ul aria-labelledby={categoriesId} className="flex flex-wrap gap-1.5">
                {CATEGORIES.map((name) => (
                  <li key={name}>
                    <Badge tone={CATEGORY_TONES[name]}>
                      {t(`categories.${name}`)}
                      <span className="font-semibold tabular-nums">
                        {format.number(current.categories?.[name] ?? 0)}
                      </span>
                    </Badge>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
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

      <section aria-labelledby={rankedId} className="grid gap-3">
        <div className="grid gap-0.5">
          <h2 id={rankedId} className="font-semibold text-[0.9375rem]">
            {t("rankedTitle")}
          </h2>
          <p className="text-muted-foreground text-xs">{t("rankedLead")}</p>
        </div>
        {current?.screened === 0 && !filtered ? null : (
          <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-3">
            <BucketControl
              summary={current}
              value={view.bucket}
              onChange={(bucket) => change({ bucket })}
            />
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
              <div className="flex items-center gap-2">
                <Switch
                  id={suggestedId}
                  checked={view.suggested}
                  onCheckedChange={(on) => change({ suggested: on })}
                />
                <Label htmlFor={suggestedId} className="font-normal text-sm">
                  {t("suggestedOnly")}
                </Label>
              </div>
              <div className="flex items-center gap-2">
                <Label htmlFor={sortId} className="whitespace-nowrap font-normal text-sm">
                  {t("sort.label")}
                </Label>
                <NativeSelect
                  id={sortId}
                  className="w-48"
                  value={view.order}
                  onChange={(event) => change({ order: event.target.value as ResultSort })}
                  options={SORTS.map((order) => ({ value: order, label: t(`sort.${order}`) }))}
                />
              </div>
            </div>
          </div>
        )}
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
              filtered ? (
                <EmptyState
                  className="border-0 py-6"
                  icon={<ListOrdered />}
                  title={t("emptyFilteredTitle")}
                  description={t("emptyFiltered")}
                />
              ) : (
                <EmptyState
                  className="border-0 py-6"
                  icon={<ListOrdered />}
                  title={t("emptyTitle")}
                  description={t("empty")}
                />
              )
            }
            footer={
              <PageControls
                pageIndex={page.pageIndex}
                pageSize={pageSize}
                rowsOnPage={rows.length}
                total={total}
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

      {view.candidate ? (
        <EvaluationSheet
          key={view.candidate}
          jobId={jobId}
          applicationId={view.candidate}
          name={opened?.candidate.name ?? ""}
          rank={opened?.rank ?? null}
          canManage={canRank}
          canSchedule={canSchedule}
          onSchedule={(name) => {
            setScheduling(new Map([[view.candidate as string, name]]));
            change({ candidate: null });
          }}
          onClose={() => change({ candidate: null })}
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

/** A result scored before C8-39 with knock-outs flagged; since then eligibility says it. */
function flagged(row: RankedApplication): boolean {
  return row.scoring_version !== 2 && row.knockouts.length > 0;
}

/** The ranked lists as a segmented control: all, or eligible, to review or not eligible alone,
 * each with how many it holds. */
function BucketControl({
  summary,
  value,
  onChange,
}: {
  summary: ScreeningSummary | undefined;
  value: Bucket | null;
  onChange: (bucket: Bucket | null) => void;
}) {
  const t = useTranslations("screening.ranking.buckets");
  const format = useFormatter();
  const options: { key: Bucket | null; label: string; count: number | undefined }[] = [
    { key: null, label: t("all"), count: summary?.screened },
    ...BUCKETS.map((bucket) => ({
      key: bucket,
      label: t(bucket),
      count: summary ? (summary.buckets?.[bucket] ?? 0) : undefined,
    })),
  ];
  return (
    <fieldset className="m-0 inline-flex min-w-0 max-w-full gap-0.5 overflow-x-auto rounded-[0.625rem] border-0 bg-surface-sunken p-0.5">
      <legend className="sr-only">{t("label")}</legend>
      {options.map((option) => {
        const on = option.key === value;
        return (
          <button
            key={option.key ?? "all"}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(option.key)}
            className={cn(
              "inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 font-medium text-[0.8125rem] transition-[background-color,box-shadow,color] duration-200",
              on
                ? "bg-surface text-foreground shadow-[var(--shadow-sm)] ring-1 ring-black/[0.04] dark:ring-white/[0.06]"
                : "text-foreground/80 hover:text-foreground",
            )}
          >
            {option.label}
            {option.count === undefined ? null : (
              <>
                {" "}
                <span className="text-muted-foreground tabular-nums">
                  {format.number(option.count)}
                </span>
              </>
            )}
          </button>
        );
      })}
    </fieldset>
  );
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
