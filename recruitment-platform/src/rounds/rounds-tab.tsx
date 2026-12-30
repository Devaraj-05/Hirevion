"use client";

import { Badge, Button, EmptyState, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ListChecks } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { useJobChoices } from "@/jobs/queries";
import { getJobRounds, keys, type RoundBody, type RoundItem, saveJobRounds } from "./api";
import { RoundEditor } from "./round-editor";

/**
 * A job's Rounds tab (PRD §18, ADR-0124): the rounds its candidates go through, in order, with who
 * runs each and how many stand in it. `canEdit` is `jobs.create`, which arranges them; the API
 * checks it again. A job without rounds works as it always did, and is offered some to start from.
 */
export function RoundsTab({
  jobId,
  canEdit,
  canViewCandidates,
}: {
  jobId: string;
  canEdit: boolean;
  canViewCandidates: boolean;
}) {
  const t = useTranslations("jobs.rounds");
  const titleId = useId();
  const queryClient = useQueryClient();
  const rounds = useQuery({ queryKey: keys.job(jobId), queryFn: () => getJobRounds(jobId) });
  const [editing, setEditing] = useState(false);
  const save = useMutation({
    mutationFn: (body: RoundBody[]) => saveJobRounds(jobId, body),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.job(jobId), saved);
      setEditing(false);
      toast.success(t("saved"), {});
    },
  });
  const data = rounds.data;
  const waiting = data?.rounds.reduce((sum, item) => sum + item.waiting, 0) ?? 0;

  function edit() {
    save.reset();
    setEditing(true);
  }

  if (rounds.isPending) return <Skeleton className="h-48 w-full" />;
  if (rounds.isError || !data) return <QueryFailed onRetry={() => void rounds.refetch()} />;
  return (
    <section aria-labelledby={titleId} className="grid gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="grid gap-0.5">
          <h2 id={titleId} className="font-semibold text-[0.9375rem]">
            {t("title")}
          </h2>
          <p className="max-w-prose text-muted-foreground text-xs">{t("lead")}</p>
        </div>
        {canEdit && !editing && data.rounds.length > 0 ? (
          <Button size="sm" variant="secondary" onClick={edit}>
            {t("edit")}
          </Button>
        ) : null}
      </div>
      {editing ? (
        <Editor
          start={data.rounds.length > 0 ? data.rounds : data.suggested}
          pending={save.isPending}
          error={save.error}
          onSave={(body) => save.mutate(body)}
          onCancel={() => setEditing(false)}
        />
      ) : data.rounds.length === 0 ? (
        <EmptyState
          icon={<ListChecks />}
          title={t("emptyTitle")}
          description={
            canEdit
              ? t("empty", { rounds: data.suggested.map((item) => item.name).join(", ") })
              : t("emptyReader")
          }
          action={canEdit ? <Button onClick={edit}>{t("setUp")}</Button> : undefined}
        />
      ) : (
        <>
          <ol className="surface-card divide-y divide-separator">
            {data.rounds.map((item) => (
              <RoundLine key={item.id} item={item} jobId={jobId} linked={canViewCandidates} />
            ))}
          </ol>
          {data.unplaced > 0 && canViewCandidates ? (
            <p className="text-muted-foreground text-sm">
              {t.rich("unplaced", {
                count: data.unplaced,
                link: (words) => (
                  <Link
                    href={`/jobs/${jobId}?tab=ranking&round=none`}
                    className="text-accent underline underline-offset-4"
                  >
                    {words}
                  </Link>
                ),
              })}
            </p>
          ) : null}
          {waiting === 0 && data.unplaced === 0 ? (
            <p className="text-muted-foreground text-sm">{t("nobodyYet")}</p>
          ) : null}
        </>
      )}
      {!editing && data.archived.length > 0 ? (
        <details className="text-sm">
          <summary className="w-fit cursor-pointer text-muted-foreground">
            {t("archived", { count: data.archived.length })}
          </summary>
          <ul className="mt-2 grid gap-1 pl-4">
            {data.archived.map((item) => (
              <li key={item.id}>{t("archivedRound", { name: item.name, count: item.decided })}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}

/** The editor with what its lists offer; read only once someone edits. */
function Editor({
  start,
  ...rest
}: {
  start: Parameters<typeof RoundEditor>[0]["rounds"];
  pending: boolean;
  error: unknown;
  onSave: (rounds: RoundBody[]) => void;
  onCancel: () => void;
}) {
  const choices = useJobChoices();
  if (choices.isPending) return <Skeleton className="h-48 w-full" />;
  if (choices.isError) return <QueryFailed onRetry={() => void choices.refetch()} />;
  return <RoundEditor rounds={start} choices={choices.data} {...rest} />;
}

function RoundLine({ item, jobId, linked }: { item: RoundItem; jobId: string; linked: boolean }) {
  const t = useTranslations("jobs.rounds");
  const count = t("waiting", { count: item.waiting });
  return (
    <li className="grid gap-x-4 gap-y-1 px-5 py-4 sm:grid-cols-[minmax(0,1fr)_auto]">
      <div className="grid min-w-0 gap-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-muted-foreground text-sm tabular-nums">{item.position}</span>
          <span className="min-w-0 break-words font-medium">{item.name}</span>
          <Badge tone="neutral">{t(`kinds.${item.kind}`)}</Badge>
        </div>
        <p className="text-muted-foreground text-sm">
          {item.owner_name ? t("ownedBy", { name: item.owner_name }) : t("noOwner")}
          {item.interview_template_name
            ? ` · ${t("withTemplate", { name: item.interview_template_name })}`
            : ""}
        </p>
        {item.instructions ? (
          <p className="max-w-prose whitespace-pre-line break-words text-sm">{item.instructions}</p>
        ) : null}
      </div>
      <div className="grid content-start gap-0.5 text-sm tabular-nums sm:text-right">
        {linked && item.waiting + item.decided > 0 ? (
          <Link
            href={`/jobs/${jobId}?tab=ranking&round=${item.id}`}
            className="font-medium text-accent hover:underline"
          >
            {count}
          </Link>
        ) : (
          <span className="font-medium">{count}</span>
        )}
        {item.decided > 0 ? (
          <span className="text-muted-foreground text-xs">
            {t("decided", { count: item.decided })}
          </span>
        ) : null}
      </div>
    </li>
  );
}
