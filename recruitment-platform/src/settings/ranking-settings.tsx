"use client";

import { toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useAdminProblem } from "@/admin/problems";
import { ScoringPanel } from "@/jobs/scoring-panel";
import { getScreeningDefaults, saveScreeningDefaults } from "@/screening/api";
import { keys } from "@/screening/keys";
import { SwitchField } from "./fields";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

/** Settings > Resume ranking (C8-39, C8-40): the scoring every job starts from, and whether the AI
 * screens blind. A job with settings of its own keeps them. */
export function RankingSettings() {
  const t = useTranslations("settings.ranking");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const config = useQuery({ queryKey: keys.config(null), queryFn: getScreeningDefaults });
  const save = useMutation({
    mutationFn: (blind: boolean) => saveScreeningDefaults({ blind }),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.config(null), saved);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  return (
    <SettingsPage intro={t("intro")} query={config}>
      {(value) => (
        <>
          <SettingsSection title={t("blindTitle")}>
            <SwitchField
              label={t("blind")}
              hint={t("blindHint")}
              checked={value.blind}
              disabled={save.isPending}
              onChange={(blind) => save.mutate(blind)}
            />
          </SettingsSection>
          <ScoringPanel jobId={null} canEdit />
        </>
      )}
    </SettingsPage>
  );
}
