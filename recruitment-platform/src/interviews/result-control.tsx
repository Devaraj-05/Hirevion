"use client";

import {
  Badge,
  type BadgeTone,
  Button,
  cn,
  Dialog,
  DialogContent,
  Input,
  Label,
  Popover,
  PopoverContent,
  PopoverTrigger,
  toast,
} from "@hirevion/ui";
import { useMutation } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useRef, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { changeHiringStatus } from "@/review/api";
import type { InterviewSummary } from "./assigned-api";

/** The results a candidate gets after an interview (C8-26), in the order they're offered. */
export const RESULTS = ["selected", "rejected", "on_hold", "additional_review"] as const;
export type Result = (typeof RESULTS)[number];
type Shown = Result | "pending";

const REASON_MAX = 1000;
const TONES: Record<Shown, BadgeTone> = {
  pending: "neutral",
  selected: "success",
  rejected: "danger",
  on_hold: "warning",
  additional_review: "info",
};
const DOTS: Record<Shown, string> = {
  pending: "bg-muted-foreground",
  selected: "bg-success",
  rejected: "bg-danger",
  on_hold: "bg-warning",
  additional_review: "bg-info",
};

function isResult(value: string | null | undefined): value is Result {
  return (RESULTS as readonly (string | null | undefined)[]).includes(value);
}

/** Where the candidate stands, in the result's words: anything not yet decided is Pending. */
export function shownResult(interview: Pick<InterviewSummary, "hiring_status">): Shown {
  return isResult(interview.hiring_status) ? interview.hiring_status : "pending";
}

/** The candidate's result as text: what a list shows, as the evidence isn't there (ADR-0105). */
export function ResultBadge({ interview }: { interview: Pick<InterviewSummary, "hiring_status"> }) {
  const t = useTranslations("interviews.table");
  const shown = shownResult(interview);
  return <Badge tone={TONES[shown]}>{t(`results.${shown}`)}</Badge>;
}

/**
 * The candidate's result after an interview (PRD §72, C8-26). A button shows it and opens the
 * results this reader may give (the API's `result_choices`); each is then confirmed in a dialog
 * that says for whom, for which job and what follows, and asks why, as the audit rule wants.
 * With nothing to choose it is plain text.
 */
export function ResultControl({
  interview,
  onSaved,
}: {
  interview: InterviewSummary;
  onSaved: () => void;
}) {
  const t = useTranslations("interviews.table");
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState<Result | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const name = interview.candidate.name;
  const shown = shownResult(interview);
  const label = t(`results.${shown}`);
  const choices = (interview.result_choices ?? []).filter(isResult);

  if (choices.length === 0 && choice === null) return <ResultBadge interview={interview} />;

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            ref={trigger}
            variant="secondary"
            size="sm"
            className="gap-1.5"
            aria-label={t("resultButton", { name, result: label })}
          >
            <span aria-hidden className={cn("size-2 rounded-full", DOTS[shown])} />
            {label}
            <ChevronDown className="size-3.5 text-muted-foreground" aria-hidden />
          </Button>
        </PopoverTrigger>
        <PopoverContent
          align="end"
          className="w-56 p-1.5"
          // Once a result is chosen the dialog has the focus, not the button behind it.
          onCloseAutoFocus={(event) => {
            if (choice) event.preventDefault();
          }}
        >
          <fieldset className="grid min-w-0">
            <legend className="sr-only">{t("resultFor", { name })}</legend>
            {choices.map((result) => (
              <button
                key={result}
                type="button"
                onClick={() => {
                  setChoice(result);
                  setOpen(false);
                }}
                className="flex min-h-9 items-center gap-2 rounded-md px-2.5 text-left text-sm transition-colors hover:bg-surface-muted"
              >
                <span aria-hidden className={cn("size-2 rounded-full", DOTS[result])} />
                {t(`results.${result}`)}
              </button>
            ))}
          </fieldset>
        </PopoverContent>
      </Popover>
      {choice ? (
        <DecisionDialog
          interview={interview}
          result={choice}
          onClose={() => setChoice(null)}
          onSaved={() => {
            setChoice(null);
            onSaved();
          }}
          returnFocus={() => trigger.current?.focus()}
        />
      ) : null}
    </>
  );
}

/** The decision, made on purpose: who, for which job, what follows, and why. */
function DecisionDialog({
  interview,
  result,
  onClose,
  onSaved,
  returnFocus,
}: {
  interview: InterviewSummary;
  result: Result;
  onClose: () => void;
  onSaved: () => void;
  returnFocus: () => void;
}) {
  const t = useTranslations("interviews.table");
  const decision = useTranslations("interviews.decision");
  const problems = useAdminProblem();
  const id = useId();
  const [reason, setReason] = useState("");
  const [checked, setChecked] = useState(false);
  const name = interview.candidate.name;

  const save = useMutation({
    mutationFn: () =>
      changeHiringStatus(interview.application_id, { status: result, reason: reason.trim() }),
    onSuccess: () => {
      toast.success(t(`decided.${result}`, { name }), {});
      onSaved();
    },
    onError: problems.show,
  });

  const missing = checked && reason.trim() === "";
  function submit(event: FormEvent) {
    event.preventDefault();
    setChecked(true);
    if (reason.trim()) save.mutate();
  }

  return (
    <Dialog open onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent
        title={decision(`title.${result}`, { name, job: interview.job_title })}
        description={decision(`next.${result}`)}
        closeLabel={decision("close")}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus();
        }}
      >
        <form noValidate onSubmit={submit} className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-reason`}>{t(`whys.${result}`)}</Label>
            <Input
              id={`${id}-reason`}
              value={reason}
              maxLength={REASON_MAX}
              aria-invalid={missing ? true : undefined}
              aria-describedby={missing ? `${id}-error` : `${id}-hint`}
              onChange={(event) => setReason(event.target.value)}
            />
            {missing ? (
              <p id={`${id}-error`} role="alert" className="text-danger text-sm">
                {t("reasonMissing")}
              </p>
            ) : (
              <p id={`${id}-hint`} className="text-muted-foreground text-sm">
                {t("reasonHint")}
              </p>
            )}
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>
              {decision("cancel")}
            </Button>
            <Button
              type="submit"
              variant={result === "rejected" ? "danger" : "primary"}
              disabled={save.isPending}
            >
              {decision(`confirm.${result}`)}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
