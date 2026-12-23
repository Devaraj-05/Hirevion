"use client";

import { Button, Dialog, DialogContent, Input, Label, Textarea } from "@hirevion/ui";
import { useMutation } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  cancelInterview,
  type Interview,
  type InterviewSummary,
  isoToLocal,
  localToIso,
  rescheduleInterview,
} from "./assigned-api";

type Target = Pick<InterviewSummary, "id" | "starts_at" | "expires_at" | "booking">;

/** A new window for an interview, with an optional reason the candidate sees (PRD §24). */
export function RescheduleDialog({
  interview,
  onCancel,
  onSaved,
}: {
  interview: Target;
  onCancel: () => void;
  onSaved: (interview: Interview) => void;
}) {
  const t = useTranslations("interviews.assigned");
  const problems = useAdminProblem();
  const id = useId();
  const [startsAt, setStartsAt] = useState(isoToLocal(interview.starts_at));
  const [expiresAt, setExpiresAt] = useState(isoToLocal(interview.expires_at));
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () =>
      rescheduleInterview(interview.id, {
        starts_at: localToIso(startsAt),
        expires_at: localToIso(expiresAt),
        reason: reason.trim() || null,
      }),
    onSuccess: onSaved,
    onError: problems.show,
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent
        title={t("rescheduleTitle")}
        {...(interview.booking ? { description: t("replacesChoice") } : {})}
        closeLabel={t("close")}
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-3">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-starts`}>{t("startsAt")}</Label>
              <Input
                id={`${id}-starts`}
                type="datetime-local"
                value={startsAt}
                onChange={(event) => setStartsAt(event.target.value)}
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-expires`}>{t("expiresAt")}</Label>
              <Input
                id={`${id}-expires`}
                type="datetime-local"
                value={expiresAt}
                onChange={(event) => setExpiresAt(event.target.value)}
              />
            </div>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-reason`}>{t("reasonOptional")}</Label>
            <Textarea
              id={`${id}-reason`}
              rows={2}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("close")}
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {t("reschedule")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Cancels an interview; the candidate is told why. */
export function CancelDialog({
  interview,
  onCancel,
  onSaved,
}: {
  interview: Target;
  onCancel: () => void;
  onSaved: (interview: Interview) => void;
}) {
  const t = useTranslations("interviews.assigned");
  const problems = useAdminProblem();
  const id = useId();
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () => cancelInterview(interview.id, reason.trim()),
    onSuccess: onSaved,
    onError: problems.show,
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (reason.trim()) save.mutate();
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent title={t("cancelTitle")} description={t("cancelHint")} closeLabel={t("close")}>
        <form method="post" noValidate onSubmit={submit} className="grid gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-reason`}>{t("reason")}</Label>
            <Textarea
              id={`${id}-reason`}
              rows={3}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("close")}
            </Button>
            <Button type="submit" variant="danger" disabled={save.isPending || !reason.trim()}>
              {t("cancel")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
