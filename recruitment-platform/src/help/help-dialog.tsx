"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, cn, Dialog, DialogContent, Label, Skeleton, Textarea, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import {
  closeHelpRequest,
  getHelpRequest,
  giveMoreTime,
  type HelpWords,
  helpKeys,
  replyToHelp,
  seeHelpRequest,
  type TeamHelp,
} from "./api";

const POLL_MS = 4_000;
const TEXT_MAX = 1000;
/** Answers that fit most requests: one press puts the words in the box, to send or change. */
const QUICK = ["here", "sound", "restart", "phone"] as const;

/**
 * One candidate's request (ADR-0116): what they need, whether their interview waits, the
 * conversation, and what can be done. Opening it tells them that someone is looking.
 */
export function HelpDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const t = useTranslations("help");
  const queryClient = useQueryClient();
  const request = useQuery({
    queryKey: helpKeys.request(id),
    queryFn: () => getHelpRequest(id),
    refetchInterval: (query) => (query.state.data?.closed_at ? false : POLL_MS),
    refetchIntervalInBackground: true,
    staleTime: 0,
  });
  const data = request.data;
  const told = useRef(false);
  const waits = data?.status === "waiting";
  useEffect(() => {
    if (!waits || told.current) return;
    told.current = true;
    void seeHelpRequest(id)
      .then((next) => {
        queryClient.setQueryData(helpKeys.request(id), next);
        void queryClient.invalidateQueries({ queryKey: helpKeys.waiting });
      })
      // The candidate sees "told" a little longer; answering still works.
      .catch(() => undefined);
  }, [waits, id, queryClient]);

  const missing = isApiProblem(request.error) && request.error.status === 404;
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={data ? t("title", { name: data.candidate_name }) : t("titleUnknown")}
        closeLabel={t("close")}
        className="w-[min(38rem,calc(100vw-2rem))]"
      >
        {data ? (
          <Request help={data} onClose={onClose} />
        ) : request.isPending ? (
          <Skeleton className="h-48 w-full" />
        ) : missing ? (
          <p className="text-sm">{t("missing")}</p>
        ) : (
          <QueryFailed onRetry={() => void request.refetch()} />
        )}
      </DialogContent>
    </Dialog>
  );
}

function Request({ help, onClose }: { help: TeamHelp; onClose: () => void }) {
  const t = useTranslations("help");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const saved = (next: TeamHelp) => {
    queryClient.setQueryData(helpKeys.request(next.id), next);
    void queryClient.invalidateQueries({ queryKey: helpKeys.waiting });
    void queryClient.invalidateQueries({ queryKey: helpKeys.interview(next.interview_id) });
  };
  const more = useMutation({
    mutationFn: () => giveMoreTime(help.id),
    onSuccess: saved,
    onError: problems.show,
  });
  const close = useMutation({
    mutationFn: () => closeHelpRequest(help.id),
    onSuccess: (next) => {
      saved(next);
      toast.success(t("solvedToast"), {});
      onClose();
    },
    onError: problems.show,
  });
  const time = (at: string) => format.dateTime(new Date(at), { timeStyle: "short" });
  return (
    <div className="grid gap-4 text-sm">
      <div className="grid gap-1">
        <p className="font-medium">{t(`reasons.${help.reason}`)}</p>
        <p className="text-muted-foreground">
          {[help.job_title, help.interview_reference, t(`when.${help.asked_when}`)].join(" · ")}
        </p>
        {help.waiting_until ? (
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            {t("waitsUntil", { time: time(help.waiting_until) })}
            <Button
              size="sm"
              variant="secondary"
              disabled={more.isPending}
              onClick={() => more.mutate()}
            >
              {t("moreTime")}
            </Button>
          </p>
        ) : null}
      </div>
      <Words messages={help.messages} candidate={help.candidate_name} />
      {help.closed_at ? (
        <p className="text-muted-foreground">
          {t(help.closed_by === "candidate" ? "closedByCandidate" : "closedByTeam", {
            time: time(help.closed_at),
          })}
        </p>
      ) : (
        <>
          <Reply help={help} onSaved={saved} />
          <div className="flex flex-wrap items-center justify-between gap-3 border-separator border-t pt-4">
            <div className="grid max-w-[24rem] gap-1 text-xs">
              <p className="text-muted-foreground">{t("solvedHint")}</p>
              <Link
                href={`/jobs/${encodeURIComponent(help.job_id)}?tab=interviews`}
                className="w-fit text-accent hover:underline"
              >
                {t("openInterviews")}
              </Link>
            </div>
            <Button variant="secondary" disabled={close.isPending} onClick={() => close.mutate()}>
              {t("solved")}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}

/** What was written, oldest first; the newest stays in view. */
export function Words({
  messages,
  candidate,
}: {
  messages: readonly HelpWords[];
  candidate: string;
}) {
  const t = useTranslations("help");
  const format = useFormatter();
  const list = useRef<HTMLDivElement>(null);
  const count = messages.length;
  useEffect(() => {
    if (count > 0) list.current?.scrollTo?.({ top: list.current.scrollHeight });
  }, [count]);
  if (count === 0) return <p className="text-muted-foreground">{t("noWords")}</p>;
  return (
    <div
      ref={list}
      role="log"
      aria-label={t("messages")}
      // biome-ignore lint/a11y/noNoninteractiveTabindex: a long conversation must scroll by keyboard.
      tabIndex={0}
      className="max-h-[36vh] overflow-y-auto overscroll-contain rounded-lg bg-surface-sunken p-3"
    >
      <ol className="grid gap-3">
        {messages.map((message) => (
          <li key={message.id} className="grid gap-0.5">
            <p className="text-muted-foreground text-xs">
              <span
                className={cn("font-semibold", message.sender === "candidate" && "text-foreground")}
              >
                {message.sender === "candidate" ? candidate : (message.author ?? t("team"))}
              </span>{" "}
              <time dateTime={message.sent_at}>
                {format.dateTime(new Date(message.sent_at), { timeStyle: "short" })}
              </time>
            </p>
            <p className="whitespace-pre-wrap break-words">{message.text}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Reply({ help, onSaved }: { help: TeamHelp; onSaved: (next: TeamHelp) => void }) {
  const t = useTranslations("help");
  const problems = useAdminProblem();
  const id = useId();
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const send = useMutation({
    mutationFn: (words: string) => replyToHelp(help.id, words),
    onSuccess: (next) => {
      setText("");
      onSaved(next);
    },
    onError: problems.show,
  });
  function submit(event?: FormEvent) {
    event?.preventDefault();
    const words = text.trim();
    if (words && !send.isPending) send.mutate(words);
  }
  return (
    <form method="post" onSubmit={submit} className="grid gap-2">
      <fieldset className="flex flex-wrap gap-1.5">
        <legend className="sr-only">{t("quick.label")}</legend>
        {QUICK.map((key) => (
          <Button
            key={key}
            type="button"
            size="sm"
            variant="secondary"
            onClick={() => {
              setText(t(`quick.${key}.text`));
              box.current?.focus();
            }}
          >
            {t(`quick.${key}.label`)}
          </Button>
        ))}
      </fieldset>
      <Label htmlFor={id}>{t("reply", { name: help.candidate_name })}</Label>
      <Textarea
        ref={box}
        id={id}
        rows={3}
        maxLength={TEXT_MAX}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
          event.preventDefault();
          submit();
        }}
      />
      <div className="flex justify-end">
        <Button type="submit" disabled={send.isPending || !text.trim()}>
          {t("send")}
        </Button>
      </div>
    </form>
  );
}
