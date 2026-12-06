"use client";

import { Button, Dialog, DialogContent, toast } from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type ReactNode, useState } from "react";
import { disableUser, enableUser, resendInvitation } from "@/admin/api";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { type Recruiter, recruiterKeys } from "./api";

export type RecruiterAction = "resend" | "deactivate" | "reactivate";

/** What fits a recruiter's status: an invitation can be sent again, an active recruiter
 * deactivated and a deactivated one reactivated. */
export function actionsFor(status: Recruiter["status"]): RecruiterAction[] {
  if (status === "invited") return ["resend"];
  if (status === "active") return ["deactivate"];
  return ["reactivate"];
}

export const STATUS_TONES = { active: "success", invited: "info", disabled: "neutral" } as const;

/**
 * The recruiter changes the admin makes (the users API, behind a fresh password: step-up).
 * Deactivating asks first, since it signs them out everywhere; the others act at once. Returns
 * `run` and the confirmation to render.
 */
export function useRecruiterActions(): {
  run: (action: RecruiterAction, recruiter: Recruiter) => void;
  pending: boolean;
  confirmation: ReactNode;
} {
  const t = useTranslations("recruiters.actions");
  const withStepUp = useStepUp();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState<Recruiter | null>(null);

  const change = useMutation({
    mutationFn: async ({
      action,
      recruiter,
    }: {
      action: RecruiterAction;
      recruiter: Recruiter;
    }) => {
      await withStepUp(async () => {
        if (action === "resend") await resendInvitation(recruiter.id);
        else if (action === "deactivate") await disableUser(recruiter.id);
        else await enableUser(recruiter.id);
      });
    },
    onSuccess: (_, { action, recruiter }) => {
      toast.success(t(`done.${action}`, { name: recruiter.name, email: recruiter.email }), {});
      void queryClient.invalidateQueries({ queryKey: recruiterKeys.all });
    },
    onError: problems.show,
  });

  const run = (action: RecruiterAction, recruiter: Recruiter) => {
    if (action === "deactivate") setAsking(recruiter);
    else change.mutate({ action, recruiter });
  };

  const confirmation = asking ? (
    <Dialog open onOpenChange={(open) => (open ? undefined : setAsking(null))}>
      <DialogContent
        title={t("confirm.title", { name: asking.name })}
        description={t("confirm.body")}
        closeLabel={t("confirm.close")}
      >
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setAsking(null)}>
            {t("confirm.cancel")}
          </Button>
          <Button
            variant="danger"
            disabled={change.isPending}
            onClick={() => {
              change.mutate({ action: "deactivate", recruiter: asking });
              setAsking(null);
            }}
          >
            {t("deactivate")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  ) : null;

  return { run, pending: change.isPending, confirmation };
}
