"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Button,
  Dialog,
  DialogContent,
  Label,
  NativeSelect,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { type MoveResult, moveToRound, type RoundItem } from "./api";

/**
 * Moves the chosen candidates to a round: choosing the round shows who would move and who stays,
 * with why, before anything happens. The reason is kept in each one's history.
 */
export function MoveDialog({
  jobId,
  rounds,
  applicationIds,
  onDone,
  onCancel,
}: {
  jobId: string;
  rounds: readonly RoundItem[];
  applicationIds: readonly string[];
  onDone: (result: MoveResult) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("jobs.rounds.move");
  const problems = useAdminProblem();
  const id = useId();
  const [roundId, setRoundId] = useState("");
  const [reason, setReason] = useState("");
  const target = rounds.find((item) => item.id === roundId);
  const ids = [...applicationIds];
  const preview = useQuery({
    queryKey: ["round-preview", jobId, roundId, ids],
    queryFn: () => moveToRound(jobId, { application_ids: ids, round_id: roundId, preview: true }),
    enabled: roundId !== "",
    // Someone else may have moved or decided meanwhile: never an old answer.
    gcTime: 0,
  });
  const move = useMutation({
    mutationFn: () =>
      moveToRound(jobId, { application_ids: ids, round_id: roundId, reason: reason.trim() }),
    onSuccess: (result) => {
      toast.success(t("done", { count: result.moved.length, round: target?.name ?? "" }), {});
      onDone(result);
    },
    onError: (error) => {
      if (isApiProblem(error) && error.code === "round-archived") void preview.refetch();
      problems.show(error);
    },
  });
  const moving = preview.data?.moved ?? [];
  const staying = preview.data?.skipped ?? [];

  function submit(event: FormEvent) {
    event.preventDefault();
    if (reason.trim() && moving.length > 0 && !move.isPending) move.mutate();
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent
        title={t("title", { count: ids.length })}
        description={t("body")}
        closeLabel={t("cancel")}
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-round`}>{t("round")}</Label>
            <NativeSelect
              id={`${id}-round`}
              value={roundId}
              onChange={(event) => setRoundId(event.target.value)}
              options={[
                { value: "", label: t("choose") },
                ...rounds.map((item) => ({ value: item.id, label: item.name })),
              ]}
            />
          </div>
          <div aria-live="polite" className="grid gap-3 text-sm">
            {roundId && preview.isPending ? <Skeleton className="h-16 w-full" /> : null}
            {preview.isError ? <p className="text-danger">{t("previewFailed")}</p> : null}
            {preview.data ? (
              <>
                <p className="font-medium">
                  {moving.length > 0
                    ? t("moving", { count: moving.length, round: target?.name ?? "" })
                    : t("nobody")}
                </p>
                {moving.length > 0 ? (
                  <ul
                    aria-label={t("movingLabel")}
                    className="max-h-32 list-disc overflow-y-auto rounded-xl bg-surface-muted py-3 pr-4 pl-8"
                  >
                    {moving.map((person) => (
                      <li key={person.application_id}>{person.name}</li>
                    ))}
                  </ul>
                ) : null}
                {staying.length > 0 ? (
                  <div className="grid gap-1.5">
                    <p>{t("staying", { count: staying.length })}</p>
                    <ul
                      aria-label={t("stayingLabel")}
                      className="max-h-32 list-disc overflow-y-auto rounded-xl bg-surface-muted py-3 pr-4 pl-8"
                    >
                      {staying.map((person) => (
                        <li key={person.application_id}>
                          {t("stays", { name: person.name, why: t(`why.${person.code}`) })}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </>
            ) : null}
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-reason`}>{t("reason")}</Label>
            <Textarea
              id={`${id}-reason`}
              rows={2}
              maxLength={1000}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
            <p className="text-muted-foreground text-xs">{t("reasonHint")}</p>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("cancel")}
            </Button>
            <Button
              type="submit"
              disabled={!reason.trim() || moving.length === 0 || move.isPending}
            >
              {moving.length > 0 ? t("confirm", { count: moving.length }) : t("confirmNone")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
