"use client";

import { Button, Form, FormField, Input } from "@hirevion/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { type MfaFailure, verifySignIn } from "@/auth/api";
import { z } from "@/config/zod";

/** A six-digit code, possibly read in two halves; sent without the space. */
export const CODE_PATTERN = /^\d{3} ?\d{3}$/;

export function plainCode(code: string): string {
  return code.replace(/\s/g, "");
}

interface MfaStepProps {
  challenge: string;
  onSignedIn: () => void;
  /** The sign-in must start again (it expired, or its challenge was used). */
  onExpired: () => void;
}

/** The second step of a sign-in (ADR-0086): a code from the authenticator app, or a recovery
 * code. */
export function MfaStep({ challenge, onSignedIn, onExpired }: MfaStepProps) {
  const t = useTranslations("auth.login.mfa");
  const shared = useTranslations("mfa");
  const [recovery, setRecovery] = useState(false);
  const schema = useMemo(
    () =>
      z.object({
        code: recovery
          ? z.string().trim().min(10, t("recoveryRequired"))
          : z.string().trim().regex(CODE_PATTERN, shared("codeRequired")),
      }),
    [recovery, t, shared],
  );
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { code: "" },
  });
  const failureMessage = useMfaFailureMessage();
  const [error, setError] = useState<string | null>(null);
  const alert = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (error) alert.current?.focus();
  }, [error]);

  // The field to answer gets focus when the step starts and when the kind of code changes.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `recovery` swaps the field, which needs the focus again
  useEffect(() => {
    form.setFocus("code");
  }, [form, recovery]);

  const switchKind = () => {
    setError(null);
    form.reset({ code: "" });
    setRecovery((was) => !was);
  };

  async function submit(values: { code: string }) {
    setError(null);
    const result = await verifySignIn(
      challenge,
      recovery ? { recoveryCode: values.code.trim() } : { code: plainCode(values.code) },
    );
    if (result.ok) {
      onSignedIn();
      return;
    }
    if (result.reason === "expired") onExpired();
    else setError(failureMessage(result));
  }

  return (
    <Form form={form} onSubmit={submit} className="flex flex-col gap-4">
      <h2 className="font-medium text-base">{t("title")}</h2>
      <p className="text-muted-foreground text-sm">
        {recovery ? t("recoveryIntro") : t("codeIntro")}
      </p>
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
      {recovery ? (
        <FormField
          key="recovery"
          control={form.control}
          name="code"
          label={t("recovery")}
          render={(field) => (
            <Input autoComplete="off" autoCapitalize="none" spellCheck={false} {...field} />
          )}
        />
      ) : (
        <FormField
          key="code"
          control={form.control}
          name="code"
          label={shared("code")}
          render={(field) => (
            <Input inputMode="numeric" autoComplete="one-time-code" maxLength={7} {...field} />
          )}
        />
      )}
      <Button type="submit" disabled={form.formState.isSubmitting}>
        {t("verify")}
      </Button>
      <Button type="button" variant="ghost" onClick={switchKind}>
        {recovery ? t("useCode") : t("useRecovery")}
      </Button>
    </Form>
  );
}

/** The message for a refused code: wrong, locked out, or unavailable. */
export function useMfaFailureMessage(): (result: MfaFailure) => string {
  const t = useTranslations("auth.login.mfa");
  const shared = useTranslations("mfa");
  return (result) => {
    if (result.reason === "invalid") return shared("invalid");
    if (result.reason === "locked" && result.retryAfter !== null) {
      return t("locked", { minutes: Math.ceil(result.retryAfter / 60) });
    }
    if (result.reason === "locked") return t("lockedSoon");
    return t("unavailable");
  };
}
