"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Badge,
  Button,
  Checkbox,
  cn,
  EmptyState,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  Switch,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRightLeft,
  CalendarPlus,
  ChevronRight,
  CircleCheck,
  Columns3,
  ListOrdered,
  Mail,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { FlagBadges } from "@/candidates/flags";
import { LanguageBadge, translated } from "@/candidates/resume-language";
import { COMPARE_FEWEST, COMPARE_MOST, comparisonHref } from "@/comparison/api";
import { QueryFailed } from "@/data/query-failed";
import { useListPage, useUrlPageAddress } from "@/data/use-list-page";
import { AiLimits } from "@/evaluation/ai-limits";
import { STATUS_TONES } from "@/interviews/assigned-api";
import { ScheduleDialog } from "@/interviews/schedule-dialog";
import type { JobStatus } from "@/jobs/api";
import { type EmailText, messageKeys } from "@/messages/api";
import { ComposeDialog } from "@/messages/compose-dialog";
import { DecisionDialog } from "@/messages/decision-dialog";
import { useEmailNote } from "@/messages/email-note";
import { useMessageProblem } from "@/messages/problems";
import { getJobRounds, keys as roundKeys } from "@/rounds/api";
import { MoveDialog } from "@/rounds/move-dialog";
import { Figures } from "@/ui/figures";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PageControls } from "@/ui/page-controls";
import { Segmented } from "@/ui/segmented";
import {
  actOnApplications,
  type Bucket,
  getScreeningSummary,
  listScreeningResults,
  listUnranked,
  type MatchCategory,
  type RankedApplication,
  type ResultSort,
  rankNext,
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
/** How many at a time Rank offers to take without ticking each. */
const NEXT = [25, 50, 100, 250, 500] as const;
/** The most the API schedules, and decides on, in one request. */
const SCHEDULE_MAX = 200;
const DECIDE_MAX = 500;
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
  q: string | null;
  /** One of the job's rounds, or "none" for those in no round (ADR-0124). */
  round: string | null;
  candidate: string | null;
}
const VIEW_KEYS = ["bucket", "order", "suggested", "q", "round", "candidate"] as const;

function readView(search: URLSearchParams): View {
  const bucket = search.get("bucket") ?? "";
  const order = search.get("order") ?? "";
  return {
    bucket: (BUCKETS as readonly string[]).includes(bucket) ? (bucket as Bucket) : null,
    order: (SORTS as readonly string[]).includes(order) ? (order as ResultSort) : "rank",
    suggested: search.get("suggested") === "1",
    q: search.get("q")?.trim() || null,
    round: search.get("round") || null,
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
  const [kept, setView] = useState<View>(() => readView(new URLSearchParams(search.toString())));
  const [read, setRead] = useState(url);
  let view = kept;
  if (read !== url) {
    // Read in this very render, so the list sees the new view and its page together.
    view = readView(new URLSearchParams(search.toString()));
    setRead(url);
    setView(view);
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
    put("q", merged.q);
    put("round", merged.round);
    put("candidate", merged.candidate);
    // Another list starts at its first page; opening somebody leaves the list where it is.
    if (Object.keys(next).some((key) => key !== "candidate")) query.delete("page");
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
  const roundId = useId();
  const [view, change] = useRankingView();
  const [run, setRun] = useState<Run | null>(null);
  const [finished, setFinished] = useState<number | null>(null);
  const [selected, setSelected] = useState<ReadonlyMap<string, string>>(new Map());
  const [scheduling, setScheduling] = useState<ReadonlyMap<string, string> | null>(null);
  const [moving, setMoving] = useState(false);
  const problems = useMessageProblem();
  const emailNote = useEmailNote();
  // The decision on those chosen being made, and whether it goes against the ranking (the API
  // says so, and then wants a reason).
  const [asking, setAsking] = useState<{
    action: "shortlist" | "reject";
    people: ReadonlyMap<string, string>;
  } | null>(null);
  const [against, setAgainst] = useState(false);
  const [writing, setWriting] = useState(false);
  const decide = useMutation({
    mutationFn: (input: {
      ids: string[];
      action: "shortlist" | "reject";
      reason: string;
      email: EmailText | null;
    }) =>
      actOnApplications(jobId, {
        application_ids: input.ids,
        action: input.action,
        ...(input.reason ? { reason: input.reason } : {}),
        ...(input.email ? { email: input.email } : {}),
      }),
    onSuccess: (result, { ids, action, email }) => {
      setAsking(null);
      setSelected(new Map());
      const note = emailNote(result.email, email);
      toast.success(
        t(`decide.${action}.done`, { count: ids.length }),
        note ? { description: note } : {},
      );
      void queryClient.invalidateQueries({ queryKey: messageKeys.all });
      void queryClient.invalidateQueries({ queryKey: keys.results(jobId) });
      void queryClient.invalidateQueries({ queryKey: keys.summary(jobId) });
      // Shortlisting starts the first round for those in none.
      void queryClient.invalidateQueries({ queryKey: roundKeys.job(jobId) });
      for (const id of ids) {
        void queryClient.invalidateQueries({ queryKey: keys.application(id) });
        void queryClient.invalidateQueries({ queryKey: roundKeys.application(id) });
      }
    },
    onError: (error) => {
      if (isApiProblem(error) && error.code === "reason-required") setAgainst(true);
      else problems.show(error);
    },
  });

  const summary = useQuery({
    queryKey: keys.summary(jobId),
    queryFn: () => getScreeningSummary(jobId),
    refetchInterval: run && active ? pollMs : false,
  });
  const rounds = useQuery({ queryKey: roundKeys.job(jobId), queryFn: () => getJobRounds(jobId) });
  const live = rounds.data?.rounds ?? [];
  const roundNames = new Map(
    [...live, ...(rounds.data?.archived ?? [])].map((item) => [item.id, item.name]),
  );
  const filter = {
    bucket: view.bucket ?? undefined,
    sort: view.order === "rank" ? undefined : view.order,
    suggested: view.suggested || undefined,
    q: view.q ?? undefined,
    round: view.round ?? undefined,
  };
  const page = useListPage(
    [...keys.results(jobId), filter],
    (cursor, limit) => listScreeningResults(jobId, { ...filter, cursor, limit }),
    { address: useUrlPageAddress(), active },
  );
  const current = summary.data;
  const done = run && current ? progress(run, current) : 0;
  const filtered = view.bucket !== null || view.suggested || view.q !== null || view.round !== null;
  // How many the list shown holds: the suggested shortlist is eligible by definition. Nothing
  // counts what a search finds, or the ranked ones of one round.
  const total =
    !current || view.q || view.round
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
  function ask(action: "shortlist" | "reject", people: ReadonlyMap<string, string>) {
    if (decide.isPending || people.size > DECIDE_MAX) return;
    setAgainst(false);
    setAsking({ action, people });
  }
  // The keys of the row in focus: a decision is about those ticked, or else about that row.
  const about = (row: RankedApplication) =>
    selected.size > 0 ? selected : new Map([[row.application_id, row.candidate.name]]);
  const rowKeys = {
    x: (row: RankedApplication) => toggle(row, !selected.has(row.application_id)),
    ...(canRank
      ? {
          s: (row: RankedApplication) => ask("shortlist", about(row)),
          r: (row: RankedApplication) => ask("reject", about(row)),
        }
      : {}),
  };
  // Years to one decimal, as a number: the messages choose "yr" or "yrs" by it.
  const years = (months: number) => Math.round((months / 12) * 10) / 10;
  const dash = <span className="text-muted-foreground">{DASH}</span>;

  const columns: GroupedColumn<RankedApplication>[] = [
    // Whoever reads the ranking can compare people (Q84), so everybody can choose some.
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
        <div className="grid min-w-44 gap-1">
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
          {row.suggested ||
          flagged(row) ||
          row.blind === false ||
          hasFlags(row) ||
          translated(row.language) ? (
            <div className="flex flex-wrap gap-1">
              {row.suggested ? <Badge tone="success">{t("suggestedBadge")}</Badge> : null}
              {flagged(row) ? <Badge tone="warning">{t("knockout")}</Badge> : null}
              {row.blind === false ? <Badge tone="warning">{t("notBlindBadge")}</Badge> : null}
              <LanguageBadge language={row.language} />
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
      className: "hidden w-56 min-[1400px]:table-cell",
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
    ...(roundNames.size > 0
      ? [
          {
            id: "round",
            header: t("round"),
            className: "w-32",
            cell: (row: RankedApplication) =>
              row.round_id ? (
                <span className="line-clamp-2 break-words text-sm">
                  {roundNames.get(row.round_id) ?? DASH}
                </span>
              ) : (
                <span className="text-muted-foreground text-xs">{t("noRound")}</span>
              ),
          },
        ]
      : []),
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

  const openedAt = rows.findIndex((row) => row.application_id === view.candidate);
  const opened = rows[openedAt];
  const step = (by: 1 | -1) => {
    const to = openedAt === -1 ? undefined : rows[openedAt + by];
    return to ? () => change({ candidate: to.application_id }) : null;
  };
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

      <section aria-labelledby={rankedId} className="grid gap-3">
        <div className="grid gap-0.5">
          <h2 id={rankedId} className="font-semibold text-[0.9375rem]">
            {t("rankedTitle")}
          </h2>
          <p className="text-muted-foreground text-xs">{t("rankedLead")}</p>
          <AiLimits about="screening" />
        </div>
        {current?.screened === 0 && !filtered ? null : (
          <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-3">
            <BucketControl
              summary={view.q || view.round ? undefined : current}
              value={view.bucket}
              onChange={(bucket) => change({ bucket })}
            />
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
              <RankedSearch key={view.q ?? ""} value={view.q} onSearch={(q) => change({ q })} />
              {roundNames.size > 0 ? (
                <div className="flex items-center gap-2">
                  <Label htmlFor={roundId} className="whitespace-nowrap font-normal text-sm">
                    {t("round")}
                  </Label>
                  <NativeSelect
                    id={roundId}
                    className="w-40"
                    value={view.round ?? ""}
                    onChange={(event) => change({ round: event.target.value || null })}
                    options={[
                      { value: "", label: t("anyRound") },
                      ...[...roundNames].map(([value, label]) => ({ value, label })),
                      { value: "none", label: t("noRound") },
                    ]}
                  />
                </div>
              ) : null}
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
            rowKeys={rowKeys}
            loading={page.isLoading}
            empty={
              filtered ? (
                <EmptyState
                  className="border-0 py-6"
                  icon={<ListOrdered />}
                  title={view.q ? t("emptySearchTitle", { text: view.q }) : t("emptyFilteredTitle")}
                  description={view.q ? t("emptySearch") : t("emptyFiltered")}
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
            footer={<PageControls {...page.controls} total={total} />}
          />
        )}
        {/* Said once as the choice changes; the bar itself comes and goes. */}
        <p className="sr-only" aria-live="polite">
          {selected.size > 0 ? t("selected", { count: selected.size }) : ""}
        </p>
        {selected.size > 0 ? (
          <section
            aria-label={t("selected", { count: selected.size })}
            className="chrome sticky bottom-4 z-10 grid gap-2 rounded-[0.875rem] border border-border px-4 py-2.5 shadow-[var(--shadow-md)]"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <span className="font-medium text-sm tabular-nums">
                  {t("selected", { count: selected.size })}
                </span>
                <Button size="sm" variant="ghost" onClick={() => setSelected(new Map())}>
                  {t("clear")}
                </Button>
              </div>
              <div className="flex flex-wrap gap-2">
                {selected.size >= COMPARE_FEWEST && selected.size <= COMPARE_MOST ? (
                  <Button asChild size="sm" variant="secondary">
                    <Link href={comparisonHref(jobId, [...selected.keys()])}>
                      <Columns3 className="size-4" aria-hidden />
                      {t("compare")}
                    </Link>
                  </Button>
                ) : null}
                {canRank ? (
                  <>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-keyshortcuts="R"
                      disabled={decide.isPending || selected.size > DECIDE_MAX}
                      onClick={() => ask("reject", selected)}
                    >
                      {t("decide.rejectButton")}
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      aria-keyshortcuts="S"
                      disabled={decide.isPending || selected.size > DECIDE_MAX}
                      onClick={() => ask("shortlist", selected)}
                    >
                      {t("decide.shortlistButton")}
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={decide.isPending}
                      onClick={() => setWriting(true)}
                    >
                      <Mail className="size-4" aria-hidden />
                      {t("email")}
                    </Button>
                    {live.length > 0 ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={decide.isPending || selected.size > DECIDE_MAX}
                        onClick={() => setMoving(true)}
                      >
                        <ArrowRightLeft className="size-4" aria-hidden />
                        {t("moveToRound")}
                      </Button>
                    ) : null}
                  </>
                ) : null}
                {canSchedule ? (
                  <Button
                    size="sm"
                    disabled={selected.size > SCHEDULE_MAX}
                    onClick={() => setScheduling(new Map(selected))}
                  >
                    <CalendarPlus className="size-4" aria-hidden />
                    {t("schedule")}
                  </Button>
                ) : null}
              </div>
            </div>
            {canSchedule && selected.size > SCHEDULE_MAX ? (
              <p className="text-muted-foreground text-xs">
                {t("scheduleMax", { max: SCHEDULE_MAX })}
              </p>
            ) : null}
          </section>
        ) : null}
      </section>

      {asking ? (
        <DecisionDialog
          decision={asking.action === "reject" ? "rejected" : "shortlisted"}
          people={[...asking.people].map(([id, name]) => ({ id, name }))}
          reasonNeeded={asking.action === "reject" || against}
          againstRanking={asking.action === "shortlist" && against}
          pending={decide.isPending}
          onDecide={(decided) =>
            decide.mutate({ ids: [...asking.people.keys()], action: asking.action, ...decided })
          }
          onCancel={() => setAsking(null)}
        />
      ) : null}
      {writing ? (
        <ComposeDialog
          applicationIds={[...selected.keys()]}
          onClose={(sent) => {
            setWriting(false);
            if (sent) setSelected(new Map());
          }}
        />
      ) : null}
      {moving ? (
        <MoveDialog
          jobId={jobId}
          rounds={live}
          applicationIds={[...selected.keys()]}
          onCancel={() => setMoving(false)}
          onDone={(result) => {
            setMoving(false);
            setSelected(new Map());
            void queryClient.invalidateQueries({ queryKey: keys.results(jobId) });
            void queryClient.invalidateQueries({ queryKey: roundKeys.job(jobId) });
            for (const person of result.moved) {
              void queryClient.invalidateQueries({
                queryKey: roundKeys.application(person.application_id),
              });
            }
          }}
        />
      ) : null}
      {view.candidate ? (
        <EvaluationSheet
          jobId={jobId}
          applicationId={view.candidate}
          name={opened?.candidate.name ?? ""}
          rank={opened?.rank ?? null}
          canManage={canRank}
          canSchedule={canSchedule}
          {...(openedAt === -1
            ? {}
            : {
                walk: {
                  position: openedAt + 1,
                  total: rows.length,
                  onPrevious: step(-1),
                  onNext: step(1),
                },
              })}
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

/** Finds a ranked candidate by name or email, on Enter like the jobs' search. Emptying the box
 * shows everyone again. */
function RankedSearch({
  value,
  onSearch,
}: {
  value: string | null;
  onSearch: (q: string | null) => void;
}) {
  const t = useTranslations("screening.ranking");
  const [text, setText] = useState(value ?? "");
  function submit(event: FormEvent) {
    event.preventDefault();
    onSearch(text.trim() || null);
  }
  return (
    <form method="post" onSubmit={submit} className="w-56">
      <Input
        type="search"
        aria-label={t("search")}
        placeholder={t("searchHint")}
        maxLength={200}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          if (event.target.value === "" && value) onSearch(null);
        }}
      />
    </form>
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
  return (
    <Segmented
      label={t("label")}
      value={value ?? "all"}
      onChange={(next) => onChange(next === "all" ? null : next)}
      options={[
        { value: "all", label: t("all"), count: summary?.screened },
        ...BUCKETS.map((bucket) => ({
          value: bucket,
          label: t(bucket),
          count: summary ? (summary.buckets?.[bucket] ?? 0) : undefined,
        })),
      ]}
    />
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
  // Once some are ranked, those are what the page is for: the resumes left to rank stay folded
  // away above them until asked for, however many there are.
  const listId = useId();
  const [listed, setListed] = useState(summary.screened === 0);
  const page = useListPage(
    keys.unranked(jobId),
    (cursor, limit) => listUnranked(jobId, { cursor, limit }),
    { address: useUrlPageAddress("unranked-") },
  );
  const rank = useMutation({
    mutationFn: (input: { ids: string[]; base: ScreeningSummary }) => rankResumes(jobId, input.ids),
    onSuccess: (queued, { base }) => {
      setChosen(new Map());
      onQueued(queued, base);
    },
    onError: problems.show,
  });

  const next = useMutation({
    mutationFn: (input: { count: number; base: ScreeningSummary }) => rankNext(jobId, input.count),
    onSuccess: (queued, { base }) => onQueued(queued, base),
    onError: problems.show,
  });
  // The steps smaller than what's left, then all of it. It starts at 50.
  const left = summary.unranked;
  const steps = NEXT.filter((step) => step < left);
  const [asked, setAsked] = useState<number | null>(null);
  const batch =
    asked !== null && steps.some((step) => step === asked)
      ? asked
      : asked === null && left > 50
        ? 50
        : left;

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
      className: "hidden w-56 lg:table-cell",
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
        {chosen.size > 0 ? (
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={() => setChosen(new Map())}>
              {t("clear")}
            </Button>
            <Button
              onClick={() => rank.mutate({ ids: [...chosen.keys()], base: summary })}
              disabled={tooMany || rank.isPending}
            >
              <ListOrdered className="size-4" aria-hidden />
              {t("rank", { count: chosen.size })}
            </Button>
          </div>
        ) : (
          <div className="flex items-center gap-2">
            {steps.length > 0 ? (
              <NativeSelect
                aria-label={t("howMany")}
                className="w-32"
                value={String(batch)}
                onChange={(event) => setAsked(Number(event.target.value))}
                options={[
                  ...steps.map((step) => ({
                    value: String(step),
                    label: t("next", { count: step }),
                  })),
                  { value: String(left), label: t("allOf", { count: left }) },
                ]}
              />
            ) : null}
            <Button
              // Once some are ranked, the page's one primary button is Schedule interviews.
              variant={summary.screened > 0 ? "secondary" : "primary"}
              onClick={() => next.mutate({ count: batch, base: summary })}
              disabled={next.isPending}
            >
              <ListOrdered className="size-4" aria-hidden />
              {batch === left ? t("rankAll", { count: left }) : t("rankNext", { count: batch })}
            </Button>
          </div>
        )}
      </div>
      {outcome}
      {tooMany ? (
        <p role="alert" className="text-danger text-xs">
          {t("tooMany", { max: RANK_MAX })}
        </p>
      ) : null}
      {summary.screened > 0 ? (
        <Button
          variant="ghost"
          size="sm"
          className="-ml-2 w-fit"
          aria-expanded={listed}
          aria-controls={listId}
          onClick={() => setListed((now) => !now)}
        >
          <ChevronRight
            className={cn("size-4 transition-transform duration-200", listed && "rotate-90")}
            aria-hidden
          />
          {listed ? t("hideList") : t("showList")}
        </Button>
      ) : null}
      <div id={listId} hidden={!listed}>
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
            footer={<PageControls {...page.controls} total={summary.unranked} />}
          />
        )}
      </div>
      {notes}
    </section>
  );
}
