"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Badge, Button, Dialog, DialogContent, EmptyState, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, SearchX } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { FinishedInterviews } from "@/evaluation/finished-interviews";
import { InterviewsTable } from "@/interviews/interviews-table";
import { OfferedTimes } from "@/interviews/offered-times";
import { JobMessages } from "@/messages/job-messages";
import { SectionTabs } from "@/page/section-tabs";
import type { Me } from "@/recruiters/api";
import { RoundsTab } from "@/rounds/rounds-tab";
import { RankingTab } from "@/screening/ranking-tab";
import { PipelineStrip } from "@/ui/pipeline-strip";
import { getMustHaves, type JobStatus, type MustHaves, setJobStatus } from "./api";
import { DescriptionTab } from "./description-tab";
import { EditSheet } from "./edit-sheet";
import { MustHavesNotice, needsAttention } from "./must-haves";
import { NextStep } from "./next-step";
import { keys, useJob } from "./queries";
import { ResumesTab } from "./resumes-tab";
import { STATUS_TONES, statusActions } from "./status";

const TABS = [
  "description",
  "rounds",
  "resumes",
  "ranking",
  "interviews",
  "evaluation",
  "messages",
] as const;
type Tab = (typeof TABS)[number];

/**
 * One job (PRD §11–13, C8-24): its title, status and the moves from it, Edit details, where it
 * stands as the pipeline strip, then its tabs, kept in the URL (`?tab=`). `canEdit` is the
 * reader's `jobs.create`; the API checks every action again.
 */
export function JobPage({
  id,
  canEdit,
  canViewCandidates = false,
  canManageCandidates = false,
  canManageInterviews = false,
  canViewInterviews = false,
  canReviewInterviews = false,
  admin = null,
}: {
  id: string;
  canEdit: boolean;
  canViewCandidates?: boolean;
  canManageCandidates?: boolean;
  canManageInterviews?: boolean;
  canViewInterviews?: boolean;
  canReviewInterviews?: boolean;
  /** The reader, if they manage the recruiters: they may give the job to another one. */
  admin?: Me | null;
}) {
  const t = useTranslations("jobs");
  const titles = useTranslations("routes");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const search = useSearchParams();
  const job = useJob(id);
  const [incomplete, setIncomplete] = useState(false);
  // The move waiting to be confirmed: neither closing nor archiving can be undone.
  const [asking, setAsking] = useState<"close" | "archive" | null>(null);
  const [editing, setEditing] = useState(false);
  // Gates that would turn too many people away, shown before the job is opened (ADR-0133).
  const [gates, setGates] = useState<MustHaves | null>(null);
  const router = useRouter();

  const tabs = TABS.filter((tab) =>
    tab === "description" || tab === "rounds"
      ? true
      : tab === "interviews"
        ? canViewInterviews
        : tab === "evaluation"
          ? canReviewInterviews
          : canViewCandidates,
  );
  const asked = search.get("tab");
  const tabHref = (tab: Tab) => (tab === "description" ? `/jobs/${id}` : `/jobs/${id}?tab=${tab}`);
  const shown: Tab = tabs.find((tab) => tab === asked) ?? "description";
  // A tab is kept mounted once opened, so an upload running in one carries on during a look
  // at another; the hidden ones stop polling.
  const [opened, setOpened] = useState<ReadonlySet<Tab>>(() => new Set([shown]));
  if (!opened.has(shown)) setOpened(new Set(opened).add(shown));

  const move = useMutation({
    mutationFn: (status: JobStatus) => setJobStatus(id, status),
    onMutate: () => setIncomplete(false),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.job(id), saved);
      void queryClient.invalidateQueries({ queryKey: keys.list });
      toast.success(t("statusChanged", { status: t(`statuses.${saved.status}`) }), {});
    },
    onError: (error) => {
      if (isApiProblem(error) && error.code === "job-incomplete") setIncomplete(true);
      else problems.show(error);
    },
  });

  const open = useMutation({
    mutationFn: () =>
      queryClient.fetchQuery({ queryKey: keys.mustHaves(id), queryFn: () => getMustHaves(id) }),
    onSuccess: (found) => (needsAttention(found) ? setGates(found) : move.mutate("open")),
    // The warning is a help; without it the job can still be opened.
    onError: () => move.mutate("open"),
  });

  // The job's title is the page's h1; until it's known, the page's own name is.
  const placeholderTitle = <h1 className="sr-only">{titles("jobsDetail")}</h1>;
  if (job.isPending) {
    return (
      <>
        {placeholderTitle}
        <div className="grid gap-4">
          <Skeleton className="h-9 w-80" />
          <Skeleton className="h-16 w-full max-w-2xl" />
          <Skeleton className="h-64 w-full" />
        </div>
      </>
    );
  }
  if (job.isError) {
    const missing = isApiProblem(job.error) && job.error.status === 404;
    return (
      <>
        {placeholderTitle}
        <EmptyState
          icon={<SearchX />}
          title={missing ? t("page.notFound") : t("page.loadFailed")}
          action={
            <Button asChild variant="secondary">
              <Link href="/jobs">{t("page.back")}</Link>
            </Button>
          }
        />
      </>
    );
  }

  const current = job.data;
  return (
    <div className="grid grid-cols-1 gap-6">
      <div className="grid gap-3">
        <Link
          href="/jobs"
          className="-ml-1 flex w-fit items-center gap-0.5 text-accent text-sm hover:underline"
        >
          <ChevronLeft className="size-4" aria-hidden />
          {t("page.back")}
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="grid min-w-0 gap-1.5">
            <h1 className="text-balance font-semibold text-[1.875rem] leading-tight tracking-tight">
              {current.title}
            </h1>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground text-sm">
              <span className="tabular-nums">{current.reference}</span>
              <Badge tone={STATUS_TONES[current.status]}>{t(`statuses.${current.status}`)}</Badge>
              {current.recruiter_name ? (
                <span>{t("page.recruiter", { name: current.recruiter_name })}</span>
              ) : null}
            </div>
          </div>
          {canEdit ? (
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={() => setEditing(true)}>
                {t("page.edit")}
              </Button>
              {statusActions(current.status).map(({ action, to }) => (
                <Button
                  key={action}
                  variant={action === "open" || action === "resume" ? "primary" : "secondary"}
                  disabled={move.isPending || open.isPending}
                  onClick={() => {
                    if (action === "archive" || action === "close") setAsking(action);
                    else if (to === "open") open.mutate();
                    else move.mutate(to);
                  }}
                >
                  {t(`actions.${action}`)}
                </Button>
              ))}
            </div>
          ) : null}
        </div>
      </div>
      {incomplete ? (
        <p role="alert" className="rounded-lg bg-warning-subtle p-3 text-sm text-warning">
          {t("incomplete")}
        </p>
      ) : null}
      <div className="surface-card px-5 py-4">
        <PipelineStrip
          counts={current}
          links={{
            ...(canViewCandidates
              ? { resumes: tabHref("resumes"), ranked: tabHref("ranking") }
              : {}),
            ...(canViewInterviews ? { interviews: tabHref("interviews") } : {}),
            ...(canReviewInterviews
              ? { completed: tabHref("evaluation"), selected: tabHref("evaluation") }
              : {}),
          }}
        />
        <NextStep
          job={current}
          may={{
            rank: canManageCandidates,
            schedule: canManageInterviews,
            decide: canReviewInterviews && canViewInterviews,
          }}
          canSeeRanking={canViewCandidates}
        />
      </div>
      <div>
        <SectionTabs
          label={current.title}
          tabs={tabs.map((tab) => ({
            href: tabHref(tab),
            label: t(`page.tabs.${tab}`),
            active: tab === shown,
          }))}
        />
        {tabs
          .filter((tab) => opened.has(tab))
          .map((tab) => (
            <div key={tab} hidden={tab !== shown}>
              {tab === "description" ? (
                <DescriptionTab job={current} canEdit={canEdit} active={shown === tab} />
              ) : tab === "rounds" ? (
                <RoundsTab jobId={id} canEdit={canEdit} canViewCandidates={canViewCandidates} />
              ) : tab === "resumes" ? (
                <ResumesTab job={current} canUpload={canManageCandidates} active={shown === tab} />
              ) : tab === "ranking" ? (
                <RankingTab
                  jobId={id}
                  jobStatus={current.status}
                  canOpenJob={canEdit}
                  canRank={canManageCandidates}
                  canSchedule={canManageInterviews}
                  active={shown === tab}
                />
              ) : tab === "messages" ? (
                <JobMessages jobId={id} canManage={canManageCandidates} active={shown === tab} />
              ) : tab === "interviews" ? (
                <>
                  {canManageInterviews ? <OfferedTimes jobId={id} active={shown === tab} /> : null}
                  <InterviewsTable
                    jobId={id}
                    canManage={canManageInterviews}
                    canReview={canReviewInterviews}
                    active={shown === tab}
                  />
                </>
              ) : (
                <FinishedInterviews jobId={id} active={shown === tab} />
              )}
            </div>
          ))}
      </div>
      {canEdit ? (
        <EditSheet job={current} admin={admin} open={editing} onOpenChange={setEditing} />
      ) : null}
      {gates ? (
        <Dialog open onOpenChange={(shown) => (shown ? undefined : setGates(null))}>
          <DialogContent
            title={t("openConfirm.title", { title: current.title })}
            closeLabel={t("page.dismiss")}
          >
            <MustHavesNotice found={gates} />
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <Button
                variant="secondary"
                onClick={() => {
                  setGates(null);
                  router.push(`/jobs/${id}`);
                }}
              >
                {t("openConfirm.review")}
              </Button>
              <Button
                disabled={move.isPending}
                onClick={() => {
                  setGates(null);
                  move.mutate("open");
                }}
              >
                {t("openConfirm.confirm")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
      {asking ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setAsking(null))}>
          <DialogContent
            title={t(`${asking}Confirm.title`, { title: current.title })}
            closeLabel={t("page.dismiss")}
          >
            <p className="text-sm">{t(`${asking}Confirm.body`, { status: current.status })}</p>
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setAsking(null)}>
                {t("page.cancel")}
              </Button>
              <Button
                variant="danger"
                disabled={move.isPending}
                onClick={() => {
                  setAsking(null);
                  move.mutate(asking === "close" ? "closed" : "archived");
                }}
              >
                {t(`${asking}Confirm.confirm`)}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}
