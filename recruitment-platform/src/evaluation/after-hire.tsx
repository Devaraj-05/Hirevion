"use client";

import { NativeSelect, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useAdminProblem } from "@/admin/problems";
import { getHiringState, recordOutcome, reviewKeys, type WorkOutcome } from "@/review/api";

const OUTCOMES = ["above", "as_expected", "below", "left_early", "not_started"] as const;

/**
 * How the job went for somebody who was selected (audit Q32, ADR-0133): one choice, some months
 * later. It is only compared with the resume scores, over many people, on the Analytics page.
 */
export function AfterHire({ applicationId }: { applicationId: string }) {
  const t = useTranslations("evaluation.afterHire");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const state = useQuery({
    queryKey: reviewKeys.hiring(applicationId),
    queryFn: () => getHiringState(applicationId),
  });
  const save = useMutation({
    mutationFn: (outcome: WorkOutcome | null) => recordOutcome(applicationId, outcome),
    onSuccess: (saved) => {
      queryClient.setQueryData(reviewKeys.hiring(applicationId), saved);
      void queryClient.invalidateQueries({ queryKey: ["analytics"] });
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  const found = state.data;
  if (found?.status !== "selected" || (!found.outcome && !found.outcome_editable)) {
    return null;
  }
  return (
    <div className="grid gap-1">
      <dt className="text-muted-foreground text-xs uppercase tracking-[0.08em]">{t("title")}</dt>
      <dd className="max-w-[17rem] text-sm">
        {found.outcome_editable ? (
          <NativeSelect
            aria-label={t("title")}
            title={t("hint")}
            value={found.outcome ?? ""}
            disabled={save.isPending}
            onChange={(event) =>
              save.mutate(event.target.value === "" ? null : (event.target.value as WorkOutcome))
            }
            options={[
              { value: "", label: t("notRecorded") },
              ...OUTCOMES.map((outcome) => ({ value: outcome, label: t(`outcomes.${outcome}`) })),
            ]}
          />
        ) : found.outcome ? (
          t(`outcomes.${found.outcome}`)
        ) : null}
      </dd>
    </div>
  );
}
