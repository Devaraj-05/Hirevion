"use client";

import {
  Badge,
  type BadgeTone,
  Button,
  cn,
  Input,
  Label,
  Popover,
  PopoverContent,
  PopoverTrigger,
  toast,
} from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { type EmailText, messageKeys } from "@/messages/api";
import { DecisionDialog } from "@/messages/decision-dialog";
import { useEmailNote } from "@/messages/email-note";
import { useMessageProblem } from "@/messages/problems";
import { changeHiringStatus } from "@/review/api";
import { useShortcut } from "@/shortcuts/use-shortcut";
import type { InterviewSummary } from "./assigned-api";

/** The results a candidate gets after an interview (C8-26), in the order they're offered. */
export const RESULTS = ["selected", "rejected", "on_hold", "additional_review"] as const;
export type Result = (typeof RESULTS)[number];
type Shown = Result | "pending";
/** The results a candidate can be told of: they are decided with their email in view. */
type Told = "selected" | "rejected";
const isTold = (result: Result): result is Told => result === "selected" || result === "rejected";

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

/**
 * The candidate's result after an interview (PRD §72, C8-26). A button shows it; it opens the
 * results this reader may give (the API's `result_choices`). Choosing one asks for it as a
 * deliberate act (C8-44): who, for which job, what happens next, and why, as the audit rule
 * wants. Selecting or rejecting also offers the email that tells them (ADR-0121). With nothing
 * to choose it is plain text.
 */
export function ResultControl({
  interview,
  onSaved,
  shortcuts = false,
}: {
  interview: InterviewSummary;
  onSaved: () => void;
  /** S asks to select and R to reject, on the page that is about this one candidate. */
  shortcuts?: boolean;
}) {
  const t = useTranslations("interviews.table");
  const problems = useMessageProblem();
  const queryClient = useQueryClient();
  const emailNote = useEmailNote();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState<Exclude<Result, Told> | null>(null);
  const [telling, setTelling] = useState<Told | null>(null);
  const [reason, setReason] = useState("");
  const [checked, setChecked] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  const name = interview.candidate.name;
  const shown = shownResult(interview);
  const label = t(`results.${shown}`);
  const choices = (interview.result_choices ?? []).filter(isResult);

  // The reason's field takes the focus from the choice that opened it, which is gone.
  useEffect(() => {
    if (choice) field.current?.focus();
  }, [choice]);

  function reset(next: boolean) {
    setOpen(next);
    if (next) return;
    setChoice(null);
    setReason("");
    setChecked(false);
  }

  const save = useMutation({
    mutationFn: (input: { target: Result; reason: string; email: EmailText | null }) =>
      changeHiringStatus(interview.application_id, {
        status: input.target,
        reason: input.reason,
        ...(input.email ? { email: input.email } : {}),
      }),
    onSuccess: (state, { target, email }) => {
      const note = emailNote(state.email, email);
      toast.success(t(`decided.${target}`, { name }), note ? { description: note } : {});
      void queryClient.invalidateQueries({ queryKey: messageKeys.all });
      setTelling(null);
      reset(false);
      onSaved();
    },
    onError: problems.show,
  });

  useShortcut("s", () => choose("selected"), shortcuts && choices.includes("selected"));
  useShortcut("r", () => choose("rejected"), shortcuts && choices.includes("rejected"));

  if (choices.length === 0) {
    return <Badge tone={TONES[shown]}>{label}</Badge>;
  }

  const missing = checked && reason.trim() === "";
  function submit(event: FormEvent) {
    event.preventDefault();
    setChecked(true);
    if (choice && reason.trim()) {
      save.mutate({ target: choice, reason: reason.trim(), email: null });
    }
  }
  function choose(result: Result) {
    if (!isTold(result)) {
      setChoice(result);
      return;
    }
    reset(false);
    setTelling(result);
  }

  return (
    <>
      <Popover open={open} onOpenChange={reset}>
        <PopoverTrigger asChild>
          <Button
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
        <PopoverContent align="end" className="w-80 p-1.5">
          {choice === null ? (
            <fieldset className="grid min-w-0">
              <legend className="sr-only">{t("resultFor", { name })}</legend>
              {choices.map((result) => (
                <button
                  key={result}
                  type="button"
                  onClick={() => choose(result)}
                  className="flex min-h-9 items-center gap-2 rounded-md px-2.5 text-left text-sm transition-colors hover:bg-surface-muted"
                >
                  <span aria-hidden className={cn("size-2 rounded-full", DOTS[result])} />
                  {t(`results.${result}`)}
                </button>
              ))}
            </fieldset>
          ) : (
            <form method="post" noValidate onSubmit={submit} className="grid gap-2 p-1.5">
              <p className="font-semibold text-sm">
                {t(`asks.${choice}`, { name, job: interview.job_title })}
              </p>
              <p className="text-muted-foreground text-xs">{t("consequence", { name })}</p>
              <Label htmlFor={`${id}-reason`} className="mt-1">
                {t(`whys.${choice}`)}
              </Label>
              <Input
                ref={field}
                id={`${id}-reason`}
                value={reason}
                maxLength={REASON_MAX}
                aria-invalid={missing ? true : undefined}
                aria-describedby={missing ? `${id}-error` : `${id}-hint`}
                onChange={(event) => setReason(event.target.value)}
              />
              {missing ? (
                <p id={`${id}-error`} className="text-danger text-xs">
                  {t("reasonMissing")}
                </p>
              ) : (
                <p id={`${id}-hint`} className="text-muted-foreground text-xs">
                  {t("reasonHint")}
                </p>
              )}
              <div className="flex justify-end gap-2">
                <Button type="button" variant="ghost" size="sm" onClick={() => setChoice(null)}>
                  {t("back")}
                </Button>
                <Button type="submit" size="sm" disabled={save.isPending}>
                  {t(`confirm.${choice}`)}
                </Button>
              </div>
            </form>
          )}
        </PopoverContent>
      </Popover>
      {telling ? (
        <DecisionDialog
          decision={telling}
          people={[{ id: interview.application_id, name }]}
          job={interview.job_title}
          pending={save.isPending}
          onDecide={({ reason: why, email }) =>
            save.mutate({ target: telling, reason: why, email })
          }
          onCancel={() => setTelling(null)}
        />
      ) : null}
    </>
  );
}
