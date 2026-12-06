"use client";

import { Badge, Button, EmptyState, Input, NativeSelect } from "@hirevion/ui";
import { Briefcase, LoaderCircle, Plus } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { useUrlTableState } from "@/data/use-url-table-state";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PAGE_SIZES, PageControls, type PageSize } from "@/ui/page-controls";
import { PipelineStrip } from "@/ui/pipeline-strip";
import { type JobStatus, type JobSummary, listJobs } from "./api";
import { keys, useJobChoices } from "./queries";
import { STATUS_TONES } from "./status";
import { DESCRIPTION_FINAL, UploadJobsSheet, useUploadSheet } from "./upload-jobs";

const FILTERS = ["status", "recruiter", "q"] as const;
const ANY = "";
const POLL_MS = 3_000;

function readingDescription(job: JobSummary): boolean {
  return Boolean(job.description_status && !DESCRIPTION_FINAL.has(job.description_status));
}

/**
 * The jobs the reader reaches (PRD §11, C8-24): a recruiter's own, or everyone's for the admin,
 * who also sees whose each job is and can filter by recruiter. Each row says where the job
 * stands as a compact pipeline strip. The status tab, recruiter and search live in the URL.
 */
export function JobsTable({
  canCreate,
  canSeeRecruiters = false,
  recruiterId,
}: {
  canCreate: boolean;
  /** The admin (`admin.users.manage`): every recruiter's jobs. */
  canSeeRecruiters?: boolean;
  /** Only this recruiter's jobs, with no recruiter filter (one recruiter's page, C8-28). */
  recruiterId?: string;
}) {
  const t = useTranslations("jobs.table");
  const statuses = useTranslations("jobs.statuses");
  const format = useFormatter();
  const sheet = useUploadSheet();
  const { filters, setFilters } = useUrlTableState(FILTERS);
  const choices = useJobChoices();
  const [search, setSearch] = useState(filters.q ?? "");
  const [pageSize, setPageSize] = useState<PageSize>(PAGE_SIZES[0]);

  const query = {
    status: (filters.status || undefined) as JobStatus | undefined,
    recruiter_id: recruiterId ?? ((canSeeRecruiters && filters.recruiter) || undefined),
    q: filters.q || undefined,
  };
  const page = useCursorPage(
    [...keys.list, query, pageSize],
    (cursor) => listJobs({ ...query, cursor, limit: pageSize }),
    (rows) => (rows.some(readingDescription) ? POLL_MS : false),
  );
  const filtered = Boolean(query.status || (!recruiterId && query.recruiter_id) || query.q);

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    setFilters({ ...filters, q: search.trim() });
  }

  const columns: GroupedColumn<JobSummary>[] = [
    {
      id: "job",
      header: t("job"),
      cell: (job) => (
        <div className="grid min-w-0 gap-0.5">
          <Link
            href={`/jobs/${job.id}`}
            className="truncate font-medium hover:underline focus-visible:underline"
          >
            {job.title}
          </Link>
          <span className="flex items-center gap-1.5 text-muted-foreground text-xs">
            {readingDescription(job) ? (
              <>
                <LoaderCircle className="size-3 animate-spin" aria-hidden />
                {t("reading")}
              </>
            ) : canSeeRecruiters && job.recruiter_name ? (
              t("meta", { reference: job.reference, recruiter: job.recruiter_name })
            ) : (
              job.reference
            )}
          </span>
        </div>
      ),
    },
    {
      id: "status",
      header: t("status"),
      className: "w-28",
      cell: (job) => <Badge tone={STATUS_TONES[job.status]}>{statuses(job.status)}</Badge>,
    },
    {
      id: "pipeline",
      header: t("pipeline"),
      className: "w-[20rem]",
      cell: (job) => <PipelineStrip counts={job} compact />,
    },
    {
      id: "updated",
      header: t("updated"),
      align: "end",
      className: "hidden w-32 whitespace-nowrap text-muted-foreground xl:table-cell",
      cell: (job) => format.dateTime(new Date(job.updated_at), { dateStyle: "medium" }),
    },
  ];

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <form onSubmit={submitSearch} className="min-w-56 max-w-md flex-1">
          <Input
            type="search"
            aria-label={t("search")}
            placeholder={t("search")}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </form>
        {canSeeRecruiters && !recruiterId ? (
          <NativeSelect
            aria-label={t("recruiter")}
            className="w-52"
            value={filters.recruiter ?? ANY}
            onChange={(event) => setFilters({ ...filters, recruiter: event.target.value })}
            options={[
              { value: ANY, label: t("anyRecruiter") },
              ...(choices.data?.people ?? []).map((person) => ({
                value: person.id,
                label: person.name,
              })),
            ]}
          />
        ) : null}
      </div>
      {page.error && page.rows.length === 0 ? (
        <QueryFailed onRetry={page.refetch} />
      ) : (
        <GroupedTable
          caption={t("caption")}
          columns={columns}
          rows={page.rows}
          getRowId={(job) => job.id}
          loading={page.isLoading}
          empty={
            <EmptyState
              className="border-0 py-6"
              icon={<Briefcase />}
              title={filtered ? t("noMatchTitle") : t("emptyTitle")}
              description={filtered ? t("noMatchHint") : t("emptyHint")}
              action={
                canCreate && !filtered ? (
                  <Button onClick={sheet.open}>
                    <Plus className="size-4" aria-hidden />
                    {t("upload")}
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
              hasPrevious={page.hasPrevious}
              hasNext={page.hasNext}
              onPrevious={page.previousPage}
              onNext={page.nextPage}
              onPageSize={setPageSize}
            />
          }
        />
      )}
      {canCreate ? <UploadJobsSheet /> : null}
    </div>
  );
}
