"use client";

import {
  Badge,
  Checkbox,
  cn,
  EmptyState,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  Switch,
} from "@hirevion/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ListOrdered } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useState } from "react";
import { FlagBadges } from "@/candidates/flags";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { STATUS_TONES } from "@/interviews/assigned-api";
import { ScheduleDialog } from "@/interviews/schedule-dialog";
import type { JobStatus } from "@/jobs/api";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import {
  type Bucket,
  getScreeningSummary,
  listScreeningResults,
  type RankedApplication,
  type ResultSort,
  type ScreeningSummary,
} from "./api";
import { CATEGORY_TONES, ELIGIBILITY_TONES, EvaluationSheet } from "./evaluation-sheet";
import { keys } from "./keys";
import { RankChooser, type Run } from "./rank-chooser";
import { type Chosen, chosenFrom, SelectionBar } from "./selection-bar";

const POLL_MS = 2_000;
const DASH = "—";
/** The lists a ranking falls into (C8-39), in the order the ranking puts them. */
const BUCKETS = ["eligible", "review", "not_eligible"] as const satisfies readonly Bucket[];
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
  /** The search: part of a name or email. */
  q: string;
  bucket: Bucket | null;
  order: ResultSort;
  suggested: boolean;
  candidate: string | null;
}
const VIEW_KEYS = ["q", "bucket", "order", "suggested", "candidate"] as const;

function readView(search: URLSearchParams): View {
  const bucket = search.get("bucket") ?? "";
  const order = search.get("order") ?? "";
  return {
    q: search.get("q") ?? "",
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
    put("q", merged.q);
    put("bucket", merged.bucket);
    put("order", merged.order === "rank" ? null : merged.order);
    put("suggested", merged.suggested ? "1" : null);
    put("candidate", merged.candidate);
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  };
  return [view, change] as const;
}

/** How many of a run's resumes are done: each leaves the unranked count, ranked or given up
 * on, and each ranked one adds to the ranked count; resumes read meanwhile can only hide
 * progress, never invent it. */
function progress(run: Run, now: ScreeningSummary): number {
  const done = Math.max(run.unranked - now.unranked, now.screened - run.screened, 0);
  return Math.min(done, run.queued);
}

/** What a row says of the skills: the top ones shown and the gaps, or, for a result scored before
 * C8-39, how many of the required ones and which are missing. */
function skillsOf(row: RankedApplication): {
  shown: string | { matched: number; total: number } | null;
  gaps: string[];
} {
  if (row.scoring_version === 2) {
    return { shown: (row.top_skills ?? []).join(", ") || null, gaps: row.gaps ?? [] };
  }
  const matched = row.skill_match.matched_required;
  const missing = row.skill_match.missing_required;
  if (!Array.isArray(matched)) return { shown: null, gaps: [] };
  const gaps = Array.isArray(missing) ? (missing as string[]) : [];
  return { shown: { matched: matched.length, total: matched.length + gaps.length }, gaps };
}

/**
 * A job's Ranking tab (PRD §16–18, C8-25, C8-40, ADR-0106): rank the next so many of the job's read
 * resumes, follow the run, and read the ranked candidates a page at a time: eligible first, then
 * those to review, then those not eligible, or one of those lists alone, or those a search finds,
 * in the order chosen. Each opens its evaluation; those chosen are scheduled, shortlisted or
 * rejected from the bar at the bottom. `canRank` is `candidates.manage` (it also decides, here and
 * in the evaluation, and verifies); `canSchedule` is `interviews.manage`; `canOpenJob` is
 * `jobs.create`, so a draft job is opened as the interviews are scheduled. The API checks each
 * again.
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
  const sortId = useId();
  const suggestedId = useId();
  const [view, change] = useRankingView();
  const [run, setRun] = useState<Run | null>(null);
  const [finished, setFinished] = useState<number | null>(null);
  const [chosen, setChosen] = useState<ReadonlyMap<string, Chosen>>(new Map());
  const [scheduling, setScheduling] = useState<ReadonlyMap<string, string> | null>(null);
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);

  const summary = useQuery({
    queryKey: keys.summary(jobId),
    queryFn: () => getScreeningSummary(jobId),
    refetchInterval: run && active ? pollMs : false,
  });
  const filter = {
    q: view.q || undefined,
    bucket: view.bucket ?? undefined,
    sort: view.order === "rank" ? undefined : view.order,
    suggested: view.suggested || undefined,
  };
  const page = useCursorPage([...keys.results(jobId), pageSize, filter], (cursor) =>
    listScreeningResults(jobId, { ...filter, cursor, limit: pageSize }),
  );
  const current = summary.data;
  const done = run && current ? progress(run, current) : 0;
  const filtered = view.q !== "" || view.bucket !== null || view.suggested;
  // How many the list shown holds, unless it is a search's: the suggested shortlist is eligible
  // by definition.
  const total =
    !current || view.q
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
  const mayChoose = canSchedule || canRank;
  const pageChosen = rows.length > 0 && rows.every((row) => chosen.has(row.application_id));
  function choose(some: readonly RankedApplication[], on: boolean) {
    setChosen((previous) => {
      const next = new Map(previous);
      for (const row of some) {
        if (on) next.set(row.application_id, chosenFrom(row));
        else next.delete(row.application_id);
      }
      return next;
    });
  }
  // Years to one decimal, as a number: the messages choose "yr" or "yrs" by it.
  const years = (months: number) => Math.round((months / 12) * 10) / 10;
  const dash = <span className="text-muted-foreground">{DASH}</span>;

  const columns: GroupedColumn<RankedApplication>[] = [
    ...(mayChoose
      ? [
          {
            id: "select",
            header: (
              <Checkbox
                aria-label={t("selectAll")}
                checked={pageChosen}
                onCheckedChange={(checked) => choose(rows, checked === true)}
              />
            ),
            className: "w-10 pr-0",
            cell: (row: RankedApplication) => (
              <Checkbox
                aria-label={t("select", { name: row.candidate.name })}
                checked={chosen.has(row.application_id)}
                onCheckedChange={(checked) => choose([row], checked === true)}
              />
            ),
          },
        ]
      : []),
    {
      id: "rank",
      header: t("rank"),
      className: "w-12 tabular-nums text-muted-foreground",
      cell: (row) => row.rank ?? DASH,
    },
    {
      id: "candidate",
      header: t("candidate"),
      cell: (row) => (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <button
            type="button"
            onClick={() => change({ candidate: row.application_id })}
            className="min-h-6 text-left font-medium hover:underline focus-visible:underline"
          >
            {row.candidate.name}
            <span className="sr-only">{t("openHint")}</span>
          </button>
          {row.suggested ? <Badge tone="success">{t("suggestedBadge")}</Badge> : null}
          {flagged(row) ? <Badge tone="warning">{t("knockout")}</Badge> : null}
          {row.blind === false ? <Badge tone="warning">{t("notBlindBadge")}</Badge> : null}
          <FlagBadges flags={row.candidate.flags} />
        </div>
      ),
    },
    {
      id: "score",
      header: t("score"),
      className: "w-32 whitespace-nowrap",
      cell: (row) =>
        row.scoring_version === 2 ? (
          <div className="flex items-center gap-2">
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
      className: "w-28 whitespace-nowrap",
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
      className: "hidden w-36 whitespace-nowrap tabular-nums xl:table-cell",
      cell: (row) =>
        row.total_months != null
          ? t("experienceOf", {
              relevant: format.number(years(row.relevant_months ?? 0)),
              total: years(row.total_months),
            })
          : dash,
    },
    {
      id: "skills",
      header: t("skills"),
      className: "hidden max-w-52 xl:table-cell",
      cell: (row) => {
        const { shown, gaps } = skillsOf(row);
        if (!shown && gaps.length === 0) return dash;
        const missing = gaps.length > 0 ? t("gaps", { skills: gaps.join(", ") }) : null;
        const has = !shown
          ? null
          : typeof shown === "string"
            ? t("topSkills", { skills: shown })
            : t("skillsOf", shown);
        // One line, what's missing first: the whole of it is in the evaluation.
        return (
          <span
            className="block truncate text-xs"
            title={[missing, has].filter(Boolean).join(" · ")}
          >
            {missing ? <span className="text-danger">{missing}</span> : null}
            {missing && has ? " · " : null}
            {has}
          </span>
        );
      },
    },
    {
      id: "interview",
      header: t("interview"),
      className: "hidden w-32 whitespace-nowrap xl:table-cell",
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

  return (
    <div className="grid gap-6">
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
      ) : summary.isError ? (
        <QueryFailed onRetry={() => void summary.refetch()} />
      ) : (
        <Skeleton className="h-24 w-full" />
      )}

      {/* The bar at the bottom must not cover what the keyboard reaches (WCAG 2.4.11). */}
      <section
        aria-labelledby={rankedId}
        className={cn(
          "grid gap-3",
          chosen.size > 0 && "[&_:is(a,button,select,input)]:scroll-mb-24",
        )}
      >
        <div className="grid gap-0.5">
          <h2 id={rankedId} className="font-semibold text-[0.9375rem]">
            {t("rankedTitle")}
          </h2>
          <p className="text-muted-foreground text-xs">{t("rankedLead")}</p>
        </div>
        {current?.screened === 0 && !filtered ? null : (
          <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-3">
            <RankedSearch value={view.q} onSearch={(q) => change({ q })} />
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
              view.q ? (
                <EmptyState
                  className="border-0 py-6"
                  icon={<ListOrdered />}
                  title={t("emptySearchTitle")}
                  description={t("emptySearch", { query: view.q })}
                />
              ) : filtered ? (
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

      {mayChoose && chosen.size > 0 ? (
        <SelectionBar
          jobId={jobId}
          chosen={[...chosen.values()]}
          canDecide={canRank}
          canSchedule={canSchedule}
          onSchedule={() =>
            setScheduling(new Map([...chosen.values()].map((one) => [one.id, one.name])))
          }
          onClear={() => setChosen(new Map())}
        />
      ) : null}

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
            setChosen(new Map());
            void queryClient.invalidateQueries({ queryKey: keys.results(jobId) });
          }}
        />
      ) : null}
    </div>
  );
}

/** A result scored before C8-39 with knock-outs flagged; since then eligibility says it. */
function flagged(row: RankedApplication): boolean {
  return row.scoring_version !== 2 && row.knockouts.length > 0;
}

/** Finds people in the ranked list by name or email. It applies on Enter; emptying the field (its
 * own clear button, or by hand) shows everyone again. */
function RankedSearch({ value, onSearch }: { value: string; onSearch: (q: string) => void }) {
  const t = useTranslations("screening.ranking");
  const [typed, setTyped] = useState(value);
  const [read, setRead] = useState(value);
  if (read !== value) {
    setRead(value);
    setTyped(value);
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    onSearch(typed.trim());
  }
  return (
    <search className="min-w-56 max-w-sm flex-1">
      <form onSubmit={submit}>
        <Input
          type="search"
          aria-label={t("search")}
          placeholder={t("searchPlaceholder")}
          maxLength={200}
          value={typed}
          onChange={(event) => {
            setTyped(event.target.value);
            if (event.target.value === "" && value !== "") onSearch("");
          }}
        />
      </form>
    </search>
  );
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
