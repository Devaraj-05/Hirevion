"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Checkbox, Dialog, DialogContent, Label, Skeleton } from "@hirevion/ui";
import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useRequestKeys } from "@/data/idempotency";
import { QueryFailed } from "@/data/query-failed";
import {
  type BatchDetail,
  getMessage,
  messageKeys,
  type Purpose,
  SEND_MAX,
  sendMessage,
} from "./api";
import { PeopleList, StatusCounts, settling } from "./delivery";
import { DomainWarning } from "./domain-warning";
import { emailText, timeMissing, unwritten, useDraft } from "./draft";
import {
  EmailFields,
  LeftOut,
  PreviewCard,
  unknownFields,
  usePreview,
  useShown,
} from "./email-editor";
import { useMessageProblem } from "./problems";

const POLL_MS = 3_000;

/**
 * An email to the chosen candidates: one private email each (Q42). It begins with one of the
 * organisation's texts, shows it as any of them will read it and who won't get it, and after
 * sending what becomes of each. More than one send takes go out in batches, one after another.
 * With `purpose` it's about that decision only.
 */
export function ComposeDialog({
  applicationIds,
  purpose,
  onClose,
}: {
  applicationIds: readonly string[];
  purpose?: Purpose;
  /** `sent` is whether anything went out. */
  onClose: (sent: boolean) => void;
}) {
  const t = useTranslations("emails.compose");
  const queryClient = useQueryClient();
  const problems = useMessageProblem();
  const id = useId();
  const keyFor = useRequestKeys();
  const { draft, setDraft, choices, fields, templates } = useDraft(purpose);
  const [again, setAgain] = useState(false);
  const [sent, setSent] = useState<BatchDetail[]>([]);
  const [done, setDone] = useState(0);
  const batches: string[][] = [];
  for (let at = 0; at < applicationIds.length; at += SEND_MAX) {
    batches.push(applicationIds.slice(at, at + SEND_MAX));
  }
  const next = batches[done] ?? [];
  const [show, setShow] = useShown(next);
  const preview = usePreview({ draft, applicationIds: next, show, again, fields });
  const recipients = preview.data?.recipients ?? [];
  const getting = recipients.filter((person) => !person.skip).length;
  const before = recipients.filter((person) => person.sent_before).length;

  const send = useMutation({
    mutationFn: async () => {
      if (!draft) return;
      const body = { ...emailText(draft), purpose: draft.purpose, again };
      for (let at = done; at < batches.length; at += 1) {
        try {
          const request = { ...body, application_ids: batches[at] ?? [] };
          const batch = await sendMessage(request, keyFor(request));
          setSent((previous) => [...previous, batch]);
        } catch (error) {
          // A batch in which nobody can get it doesn't keep the next one from going.
          const nobody = isApiProblem(error) && error.code === "nobody-to-email";
          if (!nobody || batches.length === 1) throw error;
        }
        setDone(at + 1);
      }
    },
    onError: (error) => {
      problems.show(error);
      void preview.refetch();
    },
    onSettled: () => void queryClient.invalidateQueries({ queryKey: messageKeys.all }),
  });

  const finished = done >= batches.length;
  const blank = draft !== null && draft !== undefined && unwritten(draft, choices);
  const wrong =
    !draft ||
    draft.subject.trim() === "" ||
    draft.body.trim() === "" ||
    timeMissing(draft) ||
    blank ||
    unknownFields(`${draft.subject}\n${draft.body}`, fields).length > 0;
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!wrong && !send.isPending) send.mutate();
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose(sent.length > 0))}>
      <DialogContent
        className="w-[min(64rem,calc(100vw-2rem))]"
        title={finished ? t("sentTitle") : t("title", { count: applicationIds.length })}
        description={finished ? t("sentLead") : t("lead")}
        closeLabel={t("close")}
      >
        {finished ? (
          <>
            <Sent batches={sent} />
            <div className="flex justify-end">
              <Button onClick={() => onClose(true)}>{t("close")}</Button>
            </div>
          </>
        ) : templates.isError ? (
          <QueryFailed onRetry={() => void templates.refetch()} />
        ) : !draft ? (
          <Skeleton className="h-96 w-full" />
        ) : (
          <form method="post" noValidate onSubmit={submit} className="grid gap-5">
            {applicationIds.length > 1 ? <DomainWarning /> : null}
            <div className="grid gap-6 lg:grid-cols-2">
              <EmailFields
                draft={draft}
                choices={choices}
                fields={fields}
                onChange={(changed) => setDraft(changed)}
              />
              <div className="grid content-start gap-4">
                <PreviewCard preview={preview} show={show} onShow={setShow} />
                <LeftOut people={recipients} />
                {before > 0 ? (
                  <div className="flex items-start gap-2.5">
                    <Checkbox
                      id={`${id}-again`}
                      checked={again}
                      onCheckedChange={(checked) => setAgain(checked === true)}
                    />
                    <Label htmlFor={`${id}-again`} className="font-normal">
                      {t("again", { count: before })}
                    </Label>
                  </div>
                ) : null}
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-3">
              {batches.length > 1 ? (
                <p aria-live="polite" className="mr-auto text-muted-foreground text-sm">
                  {t("batches", { done, count: batches.length, max: SEND_MAX })}
                </p>
              ) : blank ? (
                <p className="mr-auto text-muted-foreground text-sm">{t("unwritten")}</p>
              ) : null}
              <Button type="button" variant="ghost" onClick={() => onClose(sent.length > 0)}>
                {t("cancel")}
              </Button>
              <Button
                type="submit"
                disabled={wrong || send.isPending || !preview.data || getting === 0}
              >
                {batches.length > 1
                  ? t("sendAll", { count: applicationIds.length - done * SEND_MAX })
                  : draft.when === "now"
                    ? t("send", { count: getting })
                    : t("schedule", { count: getting })}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** What was sent, followed until nothing waits any more. */
function Sent({ batches }: { batches: readonly BatchDetail[] }) {
  const t = useTranslations("emails.compose");
  const live = useQueries({
    queries: batches.map((batch) => ({
      queryKey: messageKeys.batch(batch.id),
      queryFn: () => getMessage(batch.id),
      initialData: batch,
      refetchInterval: (query: { state: { data: BatchDetail | undefined } }) =>
        query.state.data && settling(query.state.data.counts) ? POLL_MS : (false as const),
    })),
  });
  const now = live.map((one, index) => one.data ?? (batches[index] as BatchDetail));
  if (now.length === 0) return <p className="text-sm">{t("nobody")}</p>;
  return (
    <div className="grid gap-4">
      {now.map((batch, index) => (
        <div key={batch.id} className="grid gap-2.5">
          {now.length > 1 ? (
            <h3 className="font-medium text-sm">
              {t("batch", { number: index + 1, count: now.length })}
            </h3>
          ) : null}
          <div aria-live="polite">
            <StatusCounts counts={batch.counts} />
          </div>
          <PeopleList items={batch.items} />
        </div>
      ))}
    </div>
  );
}
