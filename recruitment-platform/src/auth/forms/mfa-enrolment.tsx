"use client";

import { Button, Form, FormField, Input, Skeleton } from "@hirevion/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { confirmSignInEnrolment, type MfaSetup, startSignInEnrolment } from "@/auth/api";
import { CODE_PATTERN, plainCode, useMfaFailureMessage } from "@/auth/forms/mfa-step";
import { RecoveryCodes, SetupKey } from "@/auth/mfa-views";
import { z } from "@/config/zod";

interface MfaEnrolmentProps {
  challenge: string;
  onSignedIn: () => void;
  onExpired: () => void;
}

type Stage =
  | { kind: "loading" }
  | { kind: "failed"; message: string }
  | { kind: "setup"; setup: MfaSetup }
  | { kind: "codes"; codes: string[] };

/**
 * Setting two-step verification up during a sign-in that requires it (ADR-0086): scan the QR
 * code, confirm with a code, then save the recovery codes before going on.
 */
export function MfaEnrolment({ challenge, onSignedIn, onExpired }: MfaEnrolmentProps) {
  const t = useTranslations("auth.login.mfa");
  const shared = useTranslations("mfa");
  const failureMessage = useMfaFailureMessage();
  const [stage, setStage] = useState<Stage>({ kind: "loading" });
  const heading = useRef<HTMLHeadingElement>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: one set-up per challenge; the callbacks may change identity without needing a new one
  useEffect(() => {
    let current = true;
    void startSignInEnrolment(challenge).then((result) => {
      if (!current) return;
      if (result.ok) setStage({ kind: "setup", setup: result.setup });
      else if (result.reason === "expired") onExpired();
      else setStage({ kind: "failed", message: failureMessage(result) });
    });
    return () => {
      current = false;
    };
  }, [challenge]);

  // Each stage announces itself by moving focus to its heading.
  // biome-ignore lint/correctness/useExhaustiveDependencies: refocus when the stage changes
  useEffect(() => {
    heading.current?.focus();
  }, [stage.kind]);

  if (stage.kind === "codes") {
    return (
      <section className="flex flex-col gap-4" aria-labelledby="mfa-codes-title">
        <h2 id="mfa-codes-title" ref={heading} tabIndex={-1} className="font-medium text-base">
          {shared("codesTitle")}
        </h2>
        <RecoveryCodes codes={stage.codes} />
        <Button type="button" onClick={onSignedIn}>
          {t("saved")}
        </Button>
      </section>
    );
  }

  return (
    <section className="flex flex-col gap-4" aria-labelledby="mfa-enrol-title">
      <h2 id="mfa-enrol-title" ref={heading} tabIndex={-1} className="font-medium text-base">
        {t("enrolTitle")}
      </h2>
      <p className="text-muted-foreground text-sm">{t("enrolIntro")}</p>
      {stage.kind === "loading" ? (
        <Skeleton className="h-44 w-full" />
      ) : stage.kind === "failed" ? (
        <p role="alert" className="text-danger text-sm">
          {stage.message}
        </p>
      ) : (
        <>
          <SetupKey setup={stage.setup} />
          <ConfirmCode
            challenge={challenge}
            onEnabled={(codes) => setStage({ kind: "codes", codes })}
            onExpired={onExpired}
          />
        </>
      )}
    </section>
  );
}

function ConfirmCode({
  challenge,
  onEnabled,
  onExpired,
}: {
  challenge: string;
  onEnabled: (codes: string[]) => void;
  onExpired: () => void;
}) {
  const t = useTranslations("auth.login.mfa");
  const shared = useTranslations("mfa");
  const failureMessage = useMfaFailureMessage();
  const schema = useMemo(
    () => z.object({ code: z.string().trim().regex(CODE_PATTERN, shared("codeRequired")) }),
    [shared],
  );
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { code: "" },
  });
  const [error, setError] = useState<string | null>(null);
  const alert = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (error) alert.current?.focus();
  }, [error]);

  async function submit(values: { code: string }) {
    setError(null);
    const result = await confirmSignInEnrolment(challenge, plainCode(values.code));
    if (result.ok) onEnabled(result.recoveryCodes);
    else if (result.reason === "expired") onExpired();
    else setError(failureMessage(result));
  }

  return (
    <Form form={form} onSubmit={submit} className="flex flex-col gap-4">
      {error ? (
        <div
          ref={alert}
          role="alert"
          tabIndex={-1}
          className="rounded-md border border-danger bg-danger-subtle px-3 py-2 text-danger text-sm"
        >
          {error}
        </div>
      ) : null}
      <FormField
        control={form.control}
        name="code"
        label={shared("code")}
        render={(field) => (
          <Input inputMode="numeric" autoComplete="one-time-code" maxLength={7} {...field} />
        )}
      />
      <Button type="submit" disabled={form.formState.isSubmitting}>
        {t("turnOn")}
      </Button>
    </Form>
  );
}
