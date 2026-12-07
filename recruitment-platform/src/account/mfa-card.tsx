"use client";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  Form,
  FormField,
  Input,
  Skeleton,
} from "@hirevion/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import {
  confirmMfaSetup,
  disableMfa,
  getMfaStatus,
  type MfaSetup,
  regenerateRecoveryCodes,
  startMfaSetup,
} from "@/auth/api";
import { CODE_PATTERN, plainCode } from "@/auth/forms/mfa-step";
import { RecoveryCodes, SetupKey } from "@/auth/mfa-views";
import { z } from "@/config/zod";

const MFA = ["auth", "mfa"] as const;
const SESSIONS = ["auth", "sessions"] as const;

type Stage =
  | { kind: "status" }
  | { kind: "setup"; setup: MfaSetup }
  | { kind: "codes"; codes: string[] };

/**
 * Two-step verification in Account (D4-1, ADR-0086): set it up, replace the recovery codes, or
 * turn it off when the organisation doesn't require it. Each change confirms the password first.
 */
export function MfaCard() {
  const t = useTranslations("account.mfa");
  const shared = useTranslations("mfa");
  const format = useFormatter();
  const withStepUp = useStepUp();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: MFA, queryFn: getMfaStatus });
  const [stage, setStage] = useState<Stage>({ kind: "status" });
  const [askingOff, setAskingOff] = useState(false);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: MFA });
    void queryClient.invalidateQueries({ queryKey: SESSIONS });
  };

  const start = useMutation({
    mutationFn: () => withStepUp(startMfaSetup),
    onSuccess: (setup) => setStage({ kind: "setup", setup }),
    onError: problems.show,
  });
  const renew = useMutation({
    mutationFn: () => withStepUp(regenerateRecoveryCodes),
    onSuccess: (codes) => {
      setStage({ kind: "codes", codes });
      refresh();
    },
    onError: problems.show,
  });
  const turnOff = useMutation({
    mutationFn: () => withStepUp(disableMfa),
    onSuccess: refresh,
    onError: problems.show,
  });

  let body: ReactNode;
  if (stage.kind === "setup") {
    body = (
      <div className="flex flex-col gap-4">
        <p className="text-muted-foreground text-sm">{t("setupIntro")}</p>
        <SetupKey setup={stage.setup} />
        <ConfirmSetup
          onEnabled={(codes) => {
            setStage({ kind: "codes", codes });
            refresh();
          }}
          onCancel={() => setStage({ kind: "status" })}
        />
      </div>
    );
  } else if (stage.kind === "codes") {
    body = (
      <section aria-labelledby="account-mfa-codes" className="flex flex-col gap-3">
        <h3 id="account-mfa-codes" className="font-medium text-sm">
          {shared("codesTitle")}
        </h3>
        <RecoveryCodes codes={stage.codes} />
        <div>
          <Button type="button" onClick={() => setStage({ kind: "status" })}>
            {t("done")}
          </Button>
        </div>
      </section>
    );
  } else if (status.isPending) {
    body = <Skeleton className="h-16 w-full" />;
  } else if (status.isError) {
    body = (
      <p role="alert" className="text-danger text-sm">
        {t("loadFailed")}
      </p>
    );
  } else {
    const mfa = status.data;
    body = (
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge tone={mfa.enabled ? "success" : "neutral"}>
            {mfa.enabled ? t("on") : t("off")}
          </Badge>
          {mfa.enabled && mfa.enabled_at ? (
            <span className="text-muted-foreground">
              {t("since", {
                date: format.dateTime(new Date(mfa.enabled_at), { dateStyle: "medium" }),
              })}
            </span>
          ) : null}
        </div>
        <p className="text-muted-foreground text-sm">
          {mfa.enabled ? t("codesLeft", { count: mfa.recovery_codes_left }) : t("offIntro")}
        </p>
        {mfa.required ? <p className="text-sm">{t("required")}</p> : null}
        <div className="flex flex-wrap gap-2">
          {mfa.enabled ? (
            <>
              <Button
                type="button"
                variant="secondary"
                disabled={renew.isPending}
                onClick={() => renew.mutate()}
              >
                {t("newCodes")}
              </Button>
              {mfa.required ? null : (
                <Button type="button" variant="ghost" onClick={() => setAskingOff(true)}>
                  {t("turnOff")}
                </Button>
              )}
            </>
          ) : (
            <Button type="button" disabled={start.isPending} onClick={() => start.mutate()}>
              {t("setUp")}
            </Button>
          )}
        </div>
      </div>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <p className="text-muted-foreground text-sm">{t("intro")}</p>
        {body}
      </CardContent>
      {askingOff ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setAskingOff(false))}>
          <DialogContent title={t("offTitle")} description={t("offBody")} closeLabel={t("cancel")}>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setAskingOff(false)}>
                {t("cancel")}
              </Button>
              <Button
                type="button"
                variant="danger"
                disabled={turnOff.isPending}
                onClick={() => {
                  // Closed first, so a password confirmation opens on its own.
                  setAskingOff(false);
                  turnOff.mutate();
                }}
              >
                {t("turnOff")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </Card>
  );
}

function ConfirmSetup({
  onEnabled,
  onCancel,
}: {
  onEnabled: (codes: string[]) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("account.mfa");
  const shared = useTranslations("mfa");
  const problems = useAdminProblem();
  const schema = useMemo(
    () => z.object({ code: z.string().trim().regex(CODE_PATTERN, shared("codeRequired")) }),
    [shared],
  );
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { code: "" },
  });
  const [wrong, setWrong] = useState(false);

  async function submit(values: { code: string }) {
    setWrong(false);
    try {
      const result = await confirmMfaSetup(plainCode(values.code));
      if (result.ok) onEnabled(result.recoveryCodes);
      else setWrong(true);
    } catch (error) {
      problems.show(error);
    }
  }

  return (
    <Form form={form} onSubmit={submit} className="flex flex-col gap-3">
      {wrong ? (
        <p role="alert" className="text-danger text-sm">
          {shared("invalid")}
        </p>
      ) : null}
      <FormField
        control={form.control}
        name="code"
        label={shared("code")}
        className="max-w-xs"
        render={(field) => (
          <Input inputMode="numeric" autoComplete="one-time-code" maxLength={7} {...field} />
        )}
      />
      <div className="flex gap-2">
        <Button type="submit" disabled={form.formState.isSubmitting}>
          {t("turnOn")}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t("cancel")}
        </Button>
      </div>
    </Form>
  );
}
