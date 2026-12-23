"use client";

import { Button, Dialog, DialogContent, Label, Skeleton, Textarea } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useRef, useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { type Decision, type EmailText, SEND_MAX } from "./api";
import { emailText, timeMissing, useDraft } from "./draft";
import {
  EmailFields,
  LeftOut,
  PreviewCard,
  unknownFields,
  usePreview,
  useShown,
} from "./email-editor";

export const REASON_MAX = 1000;

export interface Decided {
  reason: string;
  /** None when they are decided about without an email. */
  email: EmailText | null;
}

/**
 * A decision about one or more candidates, with the email that tells them (Q112): the reason,
 * which stays inside, then the email's words to check. The person decides with the email or
 * without it; nothing is sent by itself. `reasonNeeded` is false while a shortlisting agrees
 * with the ranking (PRD §18); the server says when it doesn't.
 */
export function DecisionDialog({
  decision,
  people,
  job,
  reasonNeeded = true,
  againstRanking = false,
  pending,
  onDecide,
  onCancel,
}: {
  decision: Decision;
  people: readonly { id: string; name: string }[];
  /** The job's title, when one person is decided about away from the job's own page. */
  job?: string | undefined;
  reasonNeeded?: boolean;
  againstRanking?: boolean;
  pending: boolean;
  onDecide: (decided: Decided) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("emails.decide");
  const id = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  const [reason, setReason] = useState("");
  const [checked, setChecked] = useState(false);
  const { draft, setDraft, choices, fields, templates } = useDraft(decision);
  const ids = people.map((person) => person.id);
  const tooMany = ids.length > SEND_MAX;
  const [show, setShow] = useShown(ids);
  const preview = usePreview({
    draft: tooMany ? null : draft,
    applicationIds: ids,
    show,
    deciding: true,
    fields,
  });
  const recipients = preview.data?.recipients ?? [];
  const nobody = preview.data !== undefined && recipients.every((person) => person.skip);
  const wrong =
    !draft ||
    draft.subject.trim() === "" ||
    draft.body.trim() === "" ||
    timeMissing(draft) ||
    unknownFields(`${draft.subject}\n${draft.body}`, fields).length > 0;
  const missing = checked && reasonNeeded && reason.trim() === "";
  const words = { count: people.length, name: people[0]?.name ?? "", job: job ?? "" };

  function decide(withEmail: boolean) {
    setChecked(true);
    if (reasonNeeded && reason.trim() === "") {
      field.current?.focus();
      return;
    }
    if (pending) return;
    onDecide({ reason: reason.trim(), email: withEmail && draft ? emailText(draft) : null });
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    // Enter never decides by itself: the two buttons say which of the two is meant.
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent
        className="w-[min(64rem,calc(100vw-2rem))]"
        title={job ? t(`${decision}.titleFor`, words) : t(`${decision}.title`, words)}
        description={t(`${decision}.body`, words)}
        closeLabel={t("cancel")}
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-5">
          {people.length > 1 ? (
            <ul
              aria-label={t("people")}
              className="max-h-28 list-disc overflow-y-auto rounded-xl bg-surface-muted py-3 pr-4 pl-8 text-sm sm:columns-2"
            >
              {people.map((person) => (
                <li key={person.id}>{person.name}</li>
              ))}
            </ul>
          ) : null}
          <div className="grid gap-1.5">
            {againstRanking ? <p className="text-sm">{t("againstRanking")}</p> : null}
            <Label htmlFor={`${id}-reason`}>
              {reasonNeeded ? t(`${decision}.reason`) : t("reasonOptional")}
            </Label>
            <Textarea
              ref={field}
              id={`${id}-reason`}
              rows={2}
              maxLength={REASON_MAX}
              value={reason}
              aria-invalid={missing ? true : undefined}
              aria-describedby={missing ? `${id}-missing` : `${id}-hint`}
              onChange={(event) => setReason(event.target.value)}
            />
            {missing ? (
              <p id={`${id}-missing`} role="alert" className="text-danger text-xs">
                {t("reasonMissing")}
              </p>
            ) : (
              <p id={`${id}-hint`} className="text-muted-foreground text-xs">
                {t("reasonHint")}
              </p>
            )}
          </div>
          <section
            aria-labelledby={`${id}-email`}
            className="grid gap-4 border-border border-t pt-5"
          >
            <div className="grid gap-0.5">
              <h3 id={`${id}-email`} className="font-semibold text-[0.9375rem]">
                {t("emailTitle", words)}
              </h3>
              <p className="text-muted-foreground text-xs">{t("emailLead")}</p>
            </div>
            {tooMany ? (
              <p className="text-sm">{t("tooMany", { max: SEND_MAX })}</p>
            ) : templates.isError ? (
              <QueryFailed onRetry={() => void templates.refetch()} />
            ) : !draft ? (
              <Skeleton className="h-72 w-full" />
            ) : (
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
                </div>
              </div>
            )}
          </section>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("cancel")}
            </Button>
            <Button
              type="button"
              variant="secondary"
              disabled={pending}
              onClick={() => decide(false)}
            >
              {t(`${decision}.without`, words)}
            </Button>
            <Button
              type="button"
              variant={decision === "rejected" ? "danger" : "primary"}
              disabled={pending || tooMany || wrong || nobody || preview.isError}
              onClick={() => decide(true)}
            >
              {t(`${decision}.with`, words)}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
