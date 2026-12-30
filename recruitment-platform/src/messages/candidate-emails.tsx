"use client";

import { Button, Input, Label, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import {
  changeAddress,
  type CandidateEmails as Emails,
  getCandidateEmails,
  messageKeys,
  retryAddress,
} from "./api";
import { CandidateTexts } from "./candidate-texts";
import { ComposeDialog } from "./compose-dialog";
import { StatusBadge, useOutcome } from "./delivery";
import { useMessageProblem } from "./problems";

const POLL_MS = 5_000;

/**
 * The emails to one candidate about the job, with what became of each, and whether their address
 * still takes email (Q44): a wrong one is put right here. `canManage` is `candidates.manage`.
 */
export function CandidateEmails({
  applicationId,
  canManage,
}: {
  applicationId: string;
  canManage: boolean;
}) {
  const t = useTranslations("emails.candidate");
  const format = useFormatter();
  const outcome = useOutcome();
  const id = useId();
  const [writing, setWriting] = useState(false);
  const emails = useQuery({
    queryKey: messageKeys.candidate(applicationId),
    queryFn: () => getCandidateEmails(applicationId),
    refetchInterval: (query) =>
      query.state.data?.items.some((item) => item.status === "waiting") ? POLL_MS : false,
  });
  const data = emails.data;
  return (
    <section aria-labelledby={id} className="grid gap-2.5 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={id} className="font-semibold text-[0.9375rem]">
          {t("title")}
        </h3>
        {canManage && data?.address ? (
          <Button size="sm" variant="secondary" onClick={() => setWriting(true)}>
            <Mail className="size-4" aria-hidden />
            {t("write")}
          </Button>
        ) : null}
      </div>
      {emails.isError ? (
        <QueryFailed onRetry={() => void emails.refetch()} />
      ) : !data ? (
        <Skeleton className="h-16 w-full" />
      ) : (
        <>
          <Address applicationId={applicationId} emails={data} canManage={canManage} />
          {data.items.length === 0 ? (
            <p className="text-muted-foreground">{t("none")}</p>
          ) : (
            <ul className="surface-card divide-y divide-separator">
              {data.items.map((item) => {
                const more = outcome({
                  status: item.status ?? "sent",
                  reason: item.reason,
                  detail: item.detail,
                  send_at: item.send_at,
                });
                return (
                  <li key={item.id} className="grid gap-1 px-4 py-3">
                    <div className="flex items-start justify-between gap-3">
                      <span className="min-w-0 break-words font-medium">
                        {item.subject ?? t(`kinds.${item.kind}`)}
                      </span>
                      {item.status ? <StatusBadge status={item.status} /> : null}
                    </div>
                    <p className="text-muted-foreground text-xs">
                      {t("by", {
                        name: item.created_by_name ?? t("system"),
                        when: format.dateTime(new Date(item.created_at), {
                          dateStyle: "medium",
                          timeStyle: "short",
                        }),
                      })}
                    </p>
                    {more ? <p className="break-words text-xs">{more}</p> : null}
                    {item.text ? (
                      <details>
                        <summary className="cursor-pointer text-primary text-xs">
                          {t("read")}
                        </summary>
                        <p className="mt-2 whitespace-pre-wrap break-words rounded-lg bg-surface-muted p-3">
                          {item.text}
                        </p>
                      </details>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
      <CandidateTexts applicationId={applicationId} />
      {writing ? (
        <ComposeDialog applicationIds={[applicationId]} onClose={() => setWriting(false)} />
      ) : null}
    </section>
  );
}

function Address({
  applicationId,
  emails,
  canManage,
}: {
  applicationId: string;
  emails: Emails;
  canManage: boolean;
}) {
  const t = useTranslations("emails.candidate");
  const queryClient = useQueryClient();
  const problems = useMessageProblem();
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(emails.address ?? "");
  const [refused, setRefused] = useState<string | null>(null);
  const done = (now: Emails) => {
    queryClient.setQueryData(messageKeys.candidate(applicationId), now);
    void queryClient.invalidateQueries({ queryKey: messageKeys.all });
    void queryClient.invalidateQueries({ queryKey: ["interviews"] });
  };
  const change = useMutation({
    mutationFn: () => changeAddress(applicationId, value.trim()),
    onSuccess: (now) => {
      setEditing(false);
      done(now);
      toast.success(t("addressChanged"), {});
    },
    onError: (error) => {
      const known = problems.message(error);
      if (known) setRefused(known);
      else problems.show(error);
    },
  });
  const retry = useMutation({
    mutationFn: () => retryAddress(applicationId),
    onSuccess: (now) => {
      done(now);
      toast.success(t("retried"), {});
    },
    onError: problems.show,
  });
  const failing = emails.blocks.find((block) => block.reason === "bounced");
  const stopped = emails.blocks.some((block) => block.reason !== "bounced");
  function submit(event: FormEvent) {
    event.preventDefault();
    setRefused(null);
    if (value.trim()) change.mutate();
  }
  return (
    <div className="grid gap-2">
      {editing ? (
        <form method="post" noValidate onSubmit={submit} className="grid gap-2">
          <Label htmlFor={id}>{t("newAddress")}</Label>
          <Input
            id={id}
            type="email"
            value={value}
            maxLength={254}
            aria-invalid={refused ? true : undefined}
            aria-describedby={refused ? `${id}-error` : `${id}-hint`}
            onChange={(event) => setValue(event.target.value)}
          />
          {refused ? (
            <p id={`${id}-error`} role="alert" className="text-danger text-xs">
              {refused}
            </p>
          ) : (
            <p id={`${id}-hint`} className="text-muted-foreground text-xs">
              {t("addressHint")}
            </p>
          )}
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={!value.trim() || change.isPending}>
              {t("save")}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)}>
              {t("cancel")}
            </Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="min-w-0 break-all">{emails.address ?? t("noAddress")}</span>
          {canManage ? (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setValue(emails.address ?? "");
                setRefused(null);
                setEditing(true);
              }}
            >
              {emails.address ? t("change") : t("add")}
            </Button>
          ) : null}
        </div>
      )}
      {failing ? (
        <div role="note" className="grid gap-2 rounded-xl bg-danger-subtle p-3 text-sm">
          <p className="font-medium">{t("failing")}</p>
          <p className="break-words text-xs">
            {failing.detail ? t("said", { detail: failing.detail }) : t("failingLead")}
          </p>
          {canManage ? (
            <div>
              <Button
                size="sm"
                variant="secondary"
                disabled={retry.isPending}
                onClick={() => retry.mutate()}
              >
                {t("retry")}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
      {stopped ? (
        <p role="note" className="rounded-xl bg-warning-subtle p-3 text-sm">
          {t("stopped")}
        </p>
      ) : null}
    </div>
  );
}
