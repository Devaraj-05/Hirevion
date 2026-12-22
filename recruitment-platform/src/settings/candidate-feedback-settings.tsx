"use client";

import { Button, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import {
  FEEDBACK_ITEMS,
  getFeedbackSettings,
  reportKeys,
  saveFeedbackSettings,
} from "@/reports/api";
import { SwitchField } from "./fields";
import { SettingsSection } from "./settings-section";

/** Settings > Candidate feedback (Q83): the parts recruiters may share with a candidate at all.
 * A recruiter still reads, edits and approves each one. */
export function CandidateFeedbackSettings() {
  const t = useTranslations("settings.candidateFeedback");
  const settings = useQuery({
    queryKey: reportKeys.feedbackSettings,
    queryFn: getFeedbackSettings,
  });
  return (
    <div className="grid gap-6">
      <p className="text-muted-foreground text-sm">{t("intro")}</p>
      {settings.data ? (
        <Form value={settings.data} />
      ) : settings.isError ? (
        <QueryFailed onRetry={() => void settings.refetch()} />
      ) : (
        <Skeleton className="h-64 w-full" />
      )}
    </div>
  );
}

function Form({ value }: { value: Record<string, boolean> }) {
  const t = useTranslations("settings.candidateFeedback");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [saved, setSaved] = useState(value);
  const [draft, setDraft] = useState(value);
  const changed = FEEDBACK_ITEMS.some((key) => Boolean(draft[key]) !== Boolean(saved[key]));
  const save = useMutation({
    mutationFn: () => saveFeedbackSettings(draft),
    onSuccess: (next) => {
      queryClient.setQueryData(reportKeys.feedbackSettings, next);
      setSaved(next);
      setDraft(next);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  return (
    <form
      method="post"
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (changed) save.mutate();
      }}
    >
      <SettingsSection title={t("parts")} hint={t("never")}>
        {FEEDBACK_ITEMS.map((key) => (
          <SwitchField
            key={key}
            label={t(`items.${key}`)}
            hint={t(`hints.${key}`)}
            checked={draft[key] ?? false}
            onChange={(checked) => setDraft((now) => ({ ...now, [key]: checked }))}
          />
        ))}
      </SettingsSection>
      <div className="flex justify-end">
        <Button type="submit" disabled={!changed || save.isPending}>
          {t("save")}
        </Button>
      </div>
    </form>
  );
}
