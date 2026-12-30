"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Badge, Button, EmptyState, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, SearchX } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useId } from "react";
import { JobsTable } from "@/jobs/jobs-table";
import { PipelineStrip } from "@/ui/pipeline-strip";
import { actionsFor, STATUS_TONES, useRecruiterActions } from "./actions";
import { getRecruiter, type Me, recruiterKeys } from "./api";
import { LastActive } from "./recruiters-page";

/**
 * One recruiter (C8-28): who they are, whether they can sign in and when they last did, where
 * the work on their jobs stands (the same strip as a job's page), and their jobs, each opening
 * the job's page. The admin resends, reassigns their jobs, deactivates or reactivates from here
 * too. `me` is the reader if they may manage jobs, null otherwise.
 */
export function RecruiterPage({ id, me }: { id: string; me: Me | null }) {
  const t = useTranslations("recruiters");
  const jobsHeading = useId();
  const actions = useRecruiterActions(me);
  const recruiter = useQuery({
    queryKey: recruiterKeys.detail(id),
    queryFn: () => getRecruiter(id),
  });

  const back = (
    <Link
      href="/recruiters"
      className="-ml-1 flex w-fit items-center gap-0.5 text-accent text-sm hover:underline"
    >
      <ChevronLeft className="size-4" aria-hidden />
      {t("page.back")}
    </Link>
  );

  if (recruiter.isPending) {
    return (
      <div className="grid gap-4">
        {back}
        <Skeleton className="h-9 w-72" />
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (recruiter.isError) {
    const missing = isApiProblem(recruiter.error) && recruiter.error.status === 404;
    return (
      <div className="grid gap-4">
        {back}
        <EmptyState
          icon={<SearchX />}
          title={missing ? t("page.notFound") : t("page.loadFailed")}
          {...(missing
            ? { description: t("page.notFoundHint") }
            : {
                action: (
                  <Button variant="secondary" onClick={() => void recruiter.refetch()}>
                    {t("page.retry")}
                  </Button>
                ),
              })}
        />
      </div>
    );
  }

  const person = recruiter.data;
  return (
    <div className="grid gap-6">
      <div className="grid gap-3">
        {back}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="grid min-w-0 gap-1.5">
            <h1 className="text-balance font-semibold text-[1.875rem] leading-tight tracking-tight">
              {person.name}
            </h1>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground text-sm">
              <span>{person.email}</span>
              <Badge tone={STATUS_TONES[person.status]}>{t(`statuses.${person.status}`)}</Badge>
              <span>
                {t("page.lastActive")} <LastActive at={person.last_active_at} />
              </span>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            {actionsFor(person, me).map((action) => (
              <Button
                key={action}
                variant={action === "resend" || action === "reactivate" ? "primary" : "secondary"}
                disabled={actions.pending}
                onClick={() => actions.run(action, person)}
              >
                {t(`actions.${action}`)}
              </Button>
            ))}
          </div>
        </div>
      </div>
      <div className="surface-card px-5 py-4">
        <PipelineStrip counts={person} label={t("page.pipeline")} />
      </div>
      <section aria-labelledby={jobsHeading} className="grid gap-3">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 id={jobsHeading} className="font-semibold text-[1.0625rem] tracking-tight">
            {t("page.jobs")}
          </h2>
          <p className="text-muted-foreground text-sm tabular-nums">
            {t("page.jobsCount", { open: person.open_jobs, total: person.jobs })}
          </p>
          {person.awaiting_decision > 0 ? (
            <Badge tone="warning" className="tabular-nums">
              {t("page.awaiting", { count: person.awaiting_decision })}
            </Badge>
          ) : null}
        </div>
        <JobsTable canCreate={false} recruiterId={person.id} />
      </section>
      {actions.dialog}
    </div>
  );
}
