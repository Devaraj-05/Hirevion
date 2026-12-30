"use client";

import { Button, Label, NativeSelect, Textarea, toast } from "@hirevion/ui";
import { useMutation } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { type ProctorEvent, type ReviewOutcome, reviewEvent } from "@/interviews/proctoring-api";

const OUTCOMES: ReviewOutcome[] = ["confirmed", "false_positive", "not_relevant"];

/** What a reviewer makes of a moment, with a reason (PRD §71). It goes for every alert the
 * moment stands for. `onSettled` runs either way: some of them may have been saved. */
export function EventReview({
  interviewId,
  alerts,
  onSaved,
  onSettled,
}: {
  interviewId: string;
  alerts: readonly ProctorEvent[];
  onSaved: () => void;
  onSettled: () => void;
}) {
  const t = useTranslations("evaluation.events");
  const outcomes = useTranslations("interviews.proctoring.outcome");
  const problems = useAdminProblem();
  const id = useId();
  const [outcome, setOutcome] = useState<ReviewOutcome>("confirmed");
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: async () => {
      for (const alert of alerts) {
        await reviewEvent(interviewId, alert.id, outcome, reason.trim());
      }
    },
    onSuccess: () => {
      toast.success(t("saved"), {});
      onSaved();
    },
    onError: problems.show,
    onSettled,
  });
  return (
    <div className="grid gap-2 rounded-lg border border-border p-3">
      {alerts.length > 1 ? (
        <p className="text-muted-foreground text-sm">{t("forAll", { count: alerts.length })}</p>
      ) : null}
      <Label htmlFor={`${id}-outcome`}>{t("outcome")}</Label>
      <NativeSelect
        id={`${id}-outcome`}
        className="max-w-xs"
        value={outcome}
        onChange={(event) => setOutcome(event.target.value as ReviewOutcome)}
        options={OUTCOMES.map((value) => ({ value, label: outcomes(value) }))}
      />
      <Label htmlFor={`${id}-reason`}>{t("reason")}</Label>
      <Textarea
        id={`${id}-reason`}
        rows={2}
        maxLength={1000}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
      />
      <div>
        <Button
          size="sm"
          disabled={save.isPending || reason.trim() === ""}
          onClick={() => save.mutate()}
        >
          {t("save")}
        </Button>
      </div>
    </div>
  );
}
