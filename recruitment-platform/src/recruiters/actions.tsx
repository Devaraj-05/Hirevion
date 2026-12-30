"use client";

import { Button, Dialog, DialogContent, toast } from "@hirevion/ui";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type ReactNode, useState } from "react";
import { disableUser, enableUser, resendInvitation } from "@/admin/api";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { interviewKeys } from "@/interviews/assigned-api";
import { keys as jobKeys } from "@/jobs/queries";
import { type Me, type Recruiter, reassignJobs, recruiterKeys } from "./api";
import { type NewOwner, NewOwnerSelect } from "./new-owner";

export type RecruiterAction = "resend" | "reassign" | "deactivate" | "reactivate";

/** What fits a recruiter: an invitation can be sent again, an active recruiter deactivated and
 * a deactivated one reactivated. Whoever has jobs can hand them over, whatever their status:
 * somebody who left may have left work behind. */
export function actionsFor(
  recruiter: Pick<Recruiter, "status" | "jobs">,
  me: Me | null,
): RecruiterAction[] {
  const reassign: RecruiterAction[] = me && recruiter.jobs > 0 ? ["reassign"] : [];
  if (recruiter.status === "invited") return ["resend", ...reassign];
  if (recruiter.status === "active") return [...reassign, "deactivate"];
  return [...reassign, "reactivate"];
}

export const STATUS_TONES = { active: "success", invited: "info", disabled: "neutral" } as const;

/**
 * The recruiter changes the admin makes (the users API, behind a fresh password: step-up).
 * Deactivating asks first, since it signs them out everywhere, and offers to hand their jobs
 * over; reassigning asks who takes them; the others act at once. `me` is the reader if they may
 * manage jobs, null otherwise. Returns `run` and the open dialog to render.
 */
export function useRecruiterActions(me: Me | null): {
  run: (action: RecruiterAction, recruiter: Recruiter) => void;
  pending: boolean;
  dialog: ReactNode;
} {
  const t = useTranslations("recruiters.actions");
  const withStepUp = useStepUp();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState<{
    action: "deactivate" | "reassign";
    recruiter: Recruiter;
  } | null>(null);

  function refresh(jobsMoved: boolean) {
    void queryClient.invalidateQueries({ queryKey: recruiterKeys.all });
    if (!jobsMoved) return;
    for (const queryKey of [jobKeys.jobs, interviewKeys.list, interviewKeys.dashboard]) {
      void queryClient.invalidateQueries({ queryKey });
    }
  }

  const change = useMutation({
    mutationFn: async ({
      action,
      recruiter,
    }: {
      action: "resend" | "reactivate";
      recruiter: Recruiter;
    }) => {
      await withStepUp(async () => {
        if (action === "resend") await resendInvitation(recruiter.id);
        else await enableUser(recruiter.id);
      });
    },
    onSuccess: (_, { action, recruiter }) => {
      toast.success(t(`done.${action}`, { name: recruiter.name, email: recruiter.email }), {});
      refresh(false);
    },
    onError: problems.show,
  });

  const reassign = useMutation({
    mutationFn: ({ recruiter, to }: { recruiter: Recruiter; to: NewOwner }) =>
      reassignJobs(recruiter.id, to.id),
    onSuccess: ({ jobs }, { recruiter, to }) => {
      toast.success(t("done.reassign", { name: recruiter.name, to: to.name, jobs }), {});
      refresh(true);
    },
    onError: problems.show,
  });

  /** Signs them out first: a cancelled password check then leaves everything as it was. Their
   * jobs can still be handed over afterwards, so a failure there is said, not undone. */
  const deactivate = useMutation({
    mutationFn: async ({ recruiter, to }: { recruiter: Recruiter; to: NewOwner | null }) => {
      await withStepUp(() => disableUser(recruiter.id));
      if (!to) return null;
      return reassignJobs(recruiter.id, to.id).catch(() => "failed" as const);
    },
    onSuccess: (moved, { recruiter, to }) => {
      const name = recruiter.name;
      if (moved === "failed") toast.error(t("done.jobsStayed", { name }), {});
      else if (moved && to) {
        toast.success(t("done.deactivateMoved", { name, to: to.name, jobs: moved.jobs }), {});
      } else toast.success(t("done.deactivate", { name }), {});
      refresh(moved !== null);
    },
    onError: problems.show,
  });

  const run = (action: RecruiterAction, recruiter: Recruiter) => {
    if (action === "deactivate" || action === "reassign") setAsking({ action, recruiter });
    else change.mutate({ action, recruiter });
  };

  const close = () => setAsking(null);
  const dialog = !asking ? null : asking.action === "deactivate" ? (
    <DeactivateDialog
      recruiter={asking.recruiter}
      me={me}
      onClose={close}
      onConfirm={(to) => {
        deactivate.mutate({ recruiter: asking.recruiter, to });
        close();
      }}
    />
  ) : me ? (
    <ReassignDialog
      recruiter={asking.recruiter}
      me={me}
      onClose={close}
      onConfirm={(to) => {
        reassign.mutate({ recruiter: asking.recruiter, to });
        close();
      }}
    />
  ) : null;

  return {
    run,
    pending: change.isPending || reassign.isPending || deactivate.isPending,
    dialog,
  };
}

function DeactivateDialog({
  recruiter,
  me,
  onClose,
  onConfirm,
}: {
  recruiter: Recruiter;
  me: Me | null;
  onClose: () => void;
  onConfirm: (to: NewOwner | null) => void;
}) {
  const t = useTranslations("recruiters.actions");
  const [to, setTo] = useState<NewOwner | null>(null);
  const { name, jobs } = recruiter;
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("confirm.title", { name })}
        description={t("confirm.body")}
        closeLabel={t("confirm.close")}
      >
        <div className="grid gap-5">
          {me && jobs > 0 ? (
            <div className="grid gap-3">
              <p className="text-sm">
                {t("confirm.jobs", { name, jobs, waiting: recruiter.awaiting_decision })}
              </p>
              <NewOwnerSelect
                label={t("confirm.giveTo")}
                none={t("confirm.keep", { name })}
                from={recruiter}
                me={me}
                value={to}
                onChange={setTo}
              />
            </div>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>
              {t("confirm.cancel")}
            </Button>
            <Button variant="danger" onClick={() => onConfirm(to)}>
              {t("deactivate")}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** All of somebody's jobs to one person; a single job changes hands on its own page. */
function ReassignDialog({
  recruiter,
  me,
  onClose,
  onConfirm,
}: {
  recruiter: Recruiter;
  me: Me;
  onClose: () => void;
  onConfirm: (to: NewOwner) => void;
}) {
  const t = useTranslations("recruiters.reassign");
  const [to, setTo] = useState<NewOwner | null>(null);
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("title", { name: recruiter.name })}
        description={t("body")}
        closeLabel={t("close")}
      >
        <div className="grid gap-5">
          <NewOwnerSelect
            label={t("to")}
            none={t("choose")}
            from={recruiter}
            me={me}
            value={to}
            onChange={setTo}
          />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button disabled={!to} onClick={() => (to ? onConfirm(to) : undefined)}>
              {t("confirm", { jobs: recruiter.jobs })}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
