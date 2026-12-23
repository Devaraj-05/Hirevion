"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Badge, Button, EmptyState, Input, Label, NativeSelect } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { SearchX, Users } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { listJobs } from "@/jobs/api";
import { getJobRounds, keys as roundKeys } from "@/rounds/api";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import { type FoundCandidate, type HiringStatus, searchCandidates } from "./api";
import { applicationHref, candidateHref, Excerpt } from "./found";
import { type SearchView, STATUSES, useSearchView } from "./search-view";

/** The most jobs the filter lists; the search itself knows them all. */
const JOBS_MAX = 100;

/**
 * Every candidate the reader reaches in one search (PRD §19, ADR-0125): name, email, phone,
 * skills and the words of their resumes, with the job, round, decision and a skill to narrow it.
 * Each result says what they applied for and where the resume has the words.
 */
export function SearchPage() {
  const t = useTranslations("candidates.search");
  const statuses = useTranslations("dashboard.pipeline.status");
  const { view, change, ready } = useSearchView();
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);
  const page = useCursorPage(["candidates", "search", view, pageSize, ready], (cursor) =>
    ready
      ? searchCandidates({
          words: view.words,
          job_id: view.jobId || null,
          round_id: view.roundId || null,
          statuses: view.status ? [view.status] : [],
          skills: view.skill ? [view.skill] : [],
          limit: pageSize,
          cursor,
        })
      : Promise.resolve({ items: [], next_cursor: null, total: 0, more: false }),
  );
  const filtered = Boolean(view.jobId || view.roundId || view.status || view.skill);
  const asked = filtered || view.words.trim() !== "";
  const total = page.page?.total ?? 0;
  const loading = !ready || page.isLoading;

  const columns: GroupedColumn<FoundCandidate>[] = [
    {
      id: "candidate",
      header: t("candidate"),
      className: "align-top",
      cell: (row) => {
        const href = candidateHref(row);
        return (
          <div className="grid min-w-48 max-w-md gap-0.5">
            {href ? (
              <Link href={href} className="w-fit font-medium hover:underline">
                {row.name}
              </Link>
            ) : (
              <span className="font-medium">{row.name}</span>
            )}
            {row.headline ? (
              <span className="text-muted-foreground text-xs">{row.headline}</span>
            ) : null}
            {row.excerpt ? (
              <p className="mt-1 text-xs">
                <span className="text-muted-foreground">{t("inResume")} </span>
                <Excerpt pieces={row.excerpt} />
              </p>
            ) : null}
          </div>
        );
      },
    },
    {
      id: "contact",
      header: t("contact"),
      className: "hidden align-top lg:table-cell",
      cell: (row) => (
        <div className="grid gap-0.5 text-xs">
          {row.email ? <span className="break-all">{row.email}</span> : null}
          {row.phone ? <span className="tabular-nums">{row.phone}</span> : null}
          {row.location ? <span className="text-muted-foreground">{row.location}</span> : null}
        </div>
      ),
    },
    {
      id: "skills",
      header: t("skills"),
      className: "hidden w-56 align-top xl:table-cell",
      cell: (row) => <span className="line-clamp-2 text-xs">{row.skills.join(", ")}</span>,
    },
    {
      id: "jobs",
      header: t("applications"),
      className: "align-top",
      cell: (row) =>
        row.applications.length > 0 ? (
          <ul className="grid gap-1.5">
            {row.applications.map((application) => (
              <li key={application.id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <Link href={applicationHref(application)} className="hover:underline">
                  {application.job_title}
                </Link>
                {application.round_name ? (
                  <span className="text-muted-foreground text-xs">{application.round_name}</span>
                ) : null}
                <Badge
                  tone={
                    application.hiring_status === "selected"
                      ? "success"
                      : application.hiring_status === "rejected"
                        ? "danger"
                        : "neutral"
                  }
                >
                  {statuses(application.hiring_status)}
                </Badge>
              </li>
            ))}
          </ul>
        ) : (
          <span className="text-muted-foreground text-xs">{t("noApplications")}</span>
        ),
    },
  ];

  return (
    <div className="grid gap-5">
      <SearchForm
        // A search that came from elsewhere (Ctrl K, Back) fills the boxes again.
        key={JSON.stringify([ready, view.words, view.skill])}
        view={view}
        onChange={change}
      />
      <p aria-live="polite" className="text-muted-foreground text-sm">
        {loading || page.error
          ? ""
          : page.page?.more
            ? t("moreThan", { count: total })
            : t("count", { count: total })}
      </p>
      {page.error && page.rows.length === 0 ? (
        isApiProblem(page.error) && page.error.code === "invalid-cursor" ? (
          <QueryFailed onRetry={() => change({})} />
        ) : (
          <QueryFailed onRetry={page.refetch} />
        )
      ) : (
        <GroupedTable
          caption={t("caption")}
          columns={columns}
          rows={page.rows}
          getRowId={(row) => row.id}
          loading={loading}
          empty={
            <EmptyState
              className="border-0 py-6"
              icon={asked ? <SearchX /> : <Users />}
              title={asked ? t("nobodyTitle") : t("noneTitle")}
              description={asked ? t("nobody") : t("none")}
              action={
                asked ? (
                  <Button
                    variant="secondary"
                    onClick={() =>
                      change({ words: "", jobId: "", roundId: "", status: "", skill: "" })
                    }
                  >
                    {t("clear")}
                  </Button>
                ) : undefined
              }
            />
          }
          footer={
            <PageControls
              pageIndex={page.pageIndex}
              pageSize={pageSize}
              rowsOnPage={page.rows.length}
              total={page.page?.more ? undefined : total}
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

function SearchForm({
  view,
  onChange,
}: {
  view: SearchView;
  onChange: (next: Partial<SearchView>) => void;
}) {
  const t = useTranslations("candidates.search");
  const statuses = useTranslations("dashboard.pipeline.status");
  const id = useId();
  const [words, setWords] = useState(view.words);
  const [skill, setSkill] = useState(view.skill);
  const jobs = useQuery({
    queryKey: ["jobs", "list", "for-search"],
    queryFn: () => listJobs({ limit: JOBS_MAX }),
    staleTime: 60_000,
  });
  const rounds = useQuery({
    queryKey: roundKeys.job(view.jobId),
    queryFn: () => getJobRounds(view.jobId),
    enabled: view.jobId !== "",
  });
  const offered = [...(rounds.data?.rounds ?? []), ...(rounds.data?.archived ?? [])];
  function submit(event: FormEvent) {
    event.preventDefault();
    onChange({ words: words.trim(), skill: skill.trim() });
  }
  return (
    <search>
      <form method="post" onSubmit={submit} className="grid gap-4">
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-words`}>{t("words")}</Label>
          <div className="flex gap-2">
            <Input
              id={`${id}-words`}
              type="search"
              className="max-w-xl"
              placeholder={t("wordsHint")}
              maxLength={200}
              autoComplete="off"
              value={words}
              onChange={(event) => {
                setWords(event.target.value);
                if (event.target.value === "" && view.words) onChange({ words: "" });
              }}
            />
            <Button type="submit">{t("find")}</Button>
          </div>
        </div>
        <div className="flex flex-wrap gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-job`}>{t("job")}</Label>
            <NativeSelect
              id={`${id}-job`}
              className="w-56"
              value={view.jobId}
              // A round belongs to one job.
              onChange={(event) => onChange({ jobId: event.target.value, roundId: "" })}
              options={[
                { value: "", label: t("anyJob") },
                ...(jobs.data?.items ?? []).map((job) => ({ value: job.id, label: job.title })),
                ...(view.jobId && jobs.data && !jobs.data.items.some((job) => job.id === view.jobId)
                  ? [{ value: view.jobId, label: t("thisJob") }]
                  : []),
              ]}
            />
          </div>
          {view.jobId && offered.length > 0 ? (
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-round`}>{t("round")}</Label>
              <NativeSelect
                id={`${id}-round`}
                className="w-44"
                value={view.roundId}
                onChange={(event) => onChange({ roundId: event.target.value })}
                options={[
                  { value: "", label: t("anyRound") },
                  ...offered.map((round) => ({ value: round.id, label: round.name })),
                ]}
              />
            </div>
          ) : null}
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-status`}>{t("status")}</Label>
            <NativeSelect
              id={`${id}-status`}
              className="w-48"
              value={view.status}
              onChange={(event) => onChange({ status: event.target.value as HiringStatus | "" })}
              options={[
                { value: "", label: t("anyStatus") },
                ...STATUSES.map((status) => ({ value: status, label: statuses(status) })),
              ]}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-skill`}>{t("skill")}</Label>
            <Input
              id={`${id}-skill`}
              className="w-44"
              maxLength={100}
              value={skill}
              onChange={(event) => setSkill(event.target.value)}
              onBlur={() => {
                if (skill.trim() !== view.skill) onChange({ skill: skill.trim() });
              }}
            />
          </div>
        </div>
      </form>
    </search>
  );
}
