"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Dialog, DialogContent, Label, Textarea, toast } from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { ChosenPeople } from "@/candidates/chosen-people";
import type { InterviewStatus } from "@/interviews/assigned-api";
import { actOnApplications, type RankedApplication } from "./api";
import { keys } from "./keys";

/** What the API takes in one request. */
const SCHEDULE_MAX = 200;
const DECIDE_MAX = 500;
/** An interview still to come or under way: the API refuses a decision until it's cancelled. */
const LIVE: readonly InterviewStatus[] = ["scheduled", "invited", "in_progress", "interrupted"];

/** A candidate chosen in the ranked list, on whichever page. */
export interface Chosen {
  id: string;
  name: string;
  /** Has an interview that a decision would cut across. */
  live: boolean;
}

export function chosenFrom(row: RankedApplication): Chosen {
  return {
    id: row.application_id,
    name: row.candidate.name,
    live: row.interview_status != null && LIVE.includes(row.interview_status),
  };
}

type Decision = "shortlist" | "reject";

/**
 * What to do with the candidates chosen: a bar of chrome that stays at the bottom of the window
 * while the list scrolls under it, so choosing never moves the rows. Shortlisting acts at once
 * unless someone must be left out or it goes against the ranking (then it needs a reason, PRD
 * §18); rejecting always asks.
 */
export function SelectionBar({
  jobId,
  chosen,
  canDecide,
  canSchedule,
  onSchedule,
  onClear,
}: {
  jobId: string;
  chosen: readonly Chosen[];
  canDecide: boolean;
  canSchedule: boolean;
  onSchedule: () => void;
  onClear: () => void;
}) {
  const t = useTranslations("screening.ranking");
  const format = useFormatter();
  const problems = useAdminProblem();
  const [asking, setAsking] = useState<{ decision: Decision; against: boolean } | null>(null);
  const decide = useDecision(jobId, () => {
    setAsking(null);
    onClear();
  });
  const count = t("chosen.count", { count: chosen.length });
  const tooManyToSchedule = canSchedule && chosen.length > SCHEDULE_MAX;
  const tooManyToDecide = canDecide && chosen.length > DECIDE_MAX;

  function shortlist() {
    if (chosen.some((one) => one.live)) {
      setAsking({ decision: "shortlist", against: false });
      return;
    }
    decide.mutate(
      { decision: "shortlist", ids: chosen.map((one) => one.id), reason: null },
      {
        onError: (error) => {
          if (isApiProblem(error) && error.code === "reason-required") {
            setAsking({ decision: "shortlist", against: true });
          } else problems.show(error);
        },
      },
    );
  }

  return (
    <section
      aria-label={count}
      className="chrome sticky bottom-4 z-20 grid gap-1.5 rounded-lg border border-border px-4 py-2.5 shadow-md"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span aria-live="polite" className="font-medium text-sm tabular-nums">
            {count}
          </span>
          <Button size="sm" variant="ghost" onClick={onClear}>
            {t("chosen.clear")}
          </Button>
        </div>
        <div className="flex flex-wrap gap-2">
          {canDecide ? (
            <>
              <Button
                size="sm"
                variant="ghost"
                disabled={tooManyToDecide || decide.isPending}
                onClick={() => setAsking({ decision: "reject", against: false })}
              >
                {t("chosen.reject")}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={tooManyToDecide || decide.isPending}
                onClick={shortlist}
              >
                {t("chosen.shortlist")}
              </Button>
            </>
          ) : null}
          {canSchedule ? (
            <Button size="sm" disabled={tooManyToSchedule} onClick={onSchedule}>
              <CalendarPlus className="size-4" aria-hidden />
              {t("schedule")}
            </Button>
          ) : null}
        </div>
      </div>
      {tooManyToSchedule || tooManyToDecide ? (
        <p role="alert" className="text-danger text-xs">
          {tooManyToSchedule
            ? t("chosen.tooManySchedule", { max: format.number(SCHEDULE_MAX) })
            : null}{" "}
          {tooManyToDecide ? t("chosen.tooManyDecide", { max: format.number(DECIDE_MAX) }) : null}
        </p>
      ) : null}
      {asking ? (
        <DecisionDialog
          jobId={jobId}
          chosen={chosen}
          decision={asking.decision}
          against={asking.against}
          onDone={() => {
            setAsking(null);
            onClear();
          }}
          onCancel={() => setAsking(null)}
        />
      ) : null}
    </section>
  );
}

/** Shortlists or rejects several candidates at once, then reads the ranking again. */
function useDecision(jobId: string, onDone: () => void) {
  const t = useTranslations("screening.ranking.decision");
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { decision: Decision; ids: string[]; reason: string | null }) =>
      actOnApplications(jobId, {
        application_ids: input.ids,
        action: input.decision,
        ...(input.reason ? { reason: input.reason } : {}),
      }),
    onSuccess: (_, { decision, ids }) => {
      toast.success(t(`done.${decision}`, { count: ids.length }), {});
      void queryClient.invalidateQueries({ queryKey: keys.results(jobId) });
      void queryClient.invalidateQueries({ queryKey: keys.summary(jobId) });
      void queryClient.invalidateQueries({ queryKey: ["applications"] });
      onDone();
    },
  });
}

function DecisionDialog({
  jobId,
  chosen,
  decision,
  against: known,
  onDone,
  onCancel,
}: {
  jobId: string;
  chosen: readonly Chosen[];
  decision: Decision;
  /** The API has already said this shortlist goes against the ranking. */
  against: boolean;
  onDone: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations("screening.ranking.decision");
  const format = useFormatter();
  const problems = useAdminProblem();
  const field = useId();
  const [removed, setRemoved] = useState<ReadonlySet<string>>(new Set());
  const [reason, setReason] = useState("");
  const [against, setAgainst] = useState(known);
  const [missing, setMissing] = useState(false);
  const decide = useDecision(jobId, onDone);
  const people = chosen.filter((one) => !one.live && !removed.has(one.id));
  const leftOut = chosen.filter((one) => one.live);
  const needsReason = decision === "reject" || against;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (people.length === 0 || decide.isPending) return;
    if (needsReason && !reason.trim()) {
      setMissing(true);
      document.getElementById(field)?.focus();
      return;
    }
    decide.mutate(
      { decision, ids: people.map((one) => one.id), reason: reason.trim() || null },
      {
        onError: (error) => {
          if (isApiProblem(error) && error.code === "reason-required") setAgainst(true);
          else problems.show(error);
        },
      },
    );
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent
        title={t(`title.${decision}`, { count: people.length || chosen.length })}
        description={t(`description.${decision}`)}
        closeLabel={t("cancel")}
      >
        <form noValidate onSubmit={submit} className="grid gap-5">
          {people.length > 0 ? (
            <ChosenPeople
              label={t(`people.${decision}`)}
              people={people}
              onRemove={(id) => setRemoved((before) => new Set(before).add(id))}
            />
          ) : (
            <p className="text-sm">{t("nobody")}</p>
          )}
          {people.length > 0 && leftOut.length > 0 ? (
            <p role="note" className="rounded-xl bg-warning-subtle px-4 py-3 text-sm">
              {t("leftOut", {
                count: leftOut.length,
                names: format.list(leftOut.map((one) => one.name)),
              })}
            </p>
          ) : null}
          {people.length > 0 && needsReason ? (
            <div className="grid gap-1.5">
              <Label htmlFor={field}>{t("reason")}</Label>
              <Textarea
                id={field}
                rows={3}
                maxLength={1000}
                required
                value={reason}
                aria-invalid={missing ? true : undefined}
                aria-describedby={missing ? `${field}-error` : `${field}-hint`}
                onChange={(event) => {
                  setReason(event.target.value);
                  setMissing(false);
                }}
              />
              {missing ? (
                <p id={`${field}-error`} role="alert" className="text-danger text-xs">
                  {t("reasonMissing")}
                </p>
              ) : (
                <p
                  id={`${field}-hint`}
                  {...(against ? { role: "status" } : {})}
                  className="text-muted-foreground text-xs"
                >
                  {against ? `${t("against")} ${t("reasonHint")}` : t("reasonHint")}
                </p>
              )}
            </div>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("cancel")}
            </Button>
            {people.length > 0 ? (
              <Button
                type="submit"
                variant={decision === "reject" ? "danger" : "primary"}
                disabled={decide.isPending}
              >
                {t(`submit.${decision}`, { count: people.length })}
              </Button>
            ) : null}
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
