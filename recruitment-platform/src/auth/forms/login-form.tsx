"use client";

import { Button, Form, FormField, Input, SubmitButton } from "@hirevion/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { type SsoStartResult, signIn, startSso } from "@/auth/api";
import { MfaEnrolment } from "@/auth/forms/mfa-enrolment";
import { MfaStep } from "@/auth/forms/mfa-step";
import { safeNext } from "@/auth/next-path";
import { type PasskeyResult, signInWithPasskey } from "@/auth/passkeys";
import type { SsoReason } from "@/auth/sso-reasons";
import { passkeysSupported } from "@/auth/webauthn";
import { z } from "@/config/zod";

const PASSKEY_MESSAGE = {
  cancelled: "passkey.cancelled",
  unsupported: "passkey.unsupported",
  invalid: "passkey.invalid",
  sso: "ssoRequired",
  unavailable: "unavailable",
} as const satisfies Record<Exclude<PasskeyResult, { ok: true }>["reason"], string>;

const SSO_MESSAGE = {
  failed: "failed",
  expired: "expired",
  cancelled: "cancelled",
  "no-account": "noAccount",
  disabled: "disabled",
  domain: "domain",
} as const satisfies Record<SsoReason, string>;

interface LoginFormProps {
  /** Where to go once signed in (checked: only a path on this site). */
  next: string;
  /** Single sign-on sent the visitor back without signing them in, for this reason. */
  ssoError?: SsoReason | null;
  /** Navigation, injectable for tests. A full load, so the proxy sees the new cookie. */
  onSignedIn?: (target: string) => void;
}

function navigate(target: string): void {
  window.location.assign(target);
}

export function LoginForm({ next, ssoError = null, onSignedIn = navigate }: LoginFormProps) {
  const t = useTranslations("auth.login");
  const schema = useMemo(
    () =>
      z.object({
        email: z.string().trim().min(1, t("emailRequired")),
        password: z.string().min(1, t("passwordRequired")),
      }),
    [t],
  );
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "" },
  });
  const [error, setError] = useState<string | null>(
    ssoError ? t(`sso.${SSO_MESSAGE[ssoError]}`) : null,
  );
  const [redirecting, setRedirecting] = useState(false);
  const [second, setSecond] = useState<{ challenge: string; enrolment: boolean } | null>(null);
  // Only after hydration: the server can't know whether the browser has WebAuthn.
  const [passkeys, setPasskeys] = useState(false);
  const alert = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (error) alert.current?.focus();
  }, [error]);

  useEffect(() => setPasskeys(passkeysSupported()), []);

  async function submit(values: z.infer<typeof schema>) {
    setError(null);
    const result = await signIn(values.email, values.password);
    if (result.ok) {
      onSignedIn(safeNext(next));
      return;
    }
    if (result.reason === "mfa") {
      setSecond({ challenge: result.challenge, enrolment: result.enrolment });
      return;
    }
    if (result.reason === "invalid") setError(t("invalid"));
    else if (result.reason === "sso") setError(t("ssoRequired"));
    else if (result.reason === "locked" && result.retryAfter !== null) {
      setError(t("locked", { minutes: Math.ceil(result.retryAfter / 60) }));
    } else if (result.reason === "locked") setError(t("lockedSoon"));
    else setError(t("unavailable"));
  }

  /** Home-realm discovery: the organisation's own sign-in, found by the email's domain. */
  async function singleSignOn() {
    setError(null);
    if (!(await form.trigger("email"))) return;
    setRedirecting(true);
    const result: SsoStartResult = await startSso(form.getValues("email").trim(), safeNext(next));
    if (result.ok) {
      onSignedIn(result.redirectUrl);
      return;
    }
    setRedirecting(false);
    setError(result.reason === "none" ? t("sso.none") : t("sso.unavailable"));
  }

  /** A passkey the browser offers: no email or password (D4-5, ADR-0102). */
  async function passkey() {
    setError(null);
    setRedirecting(true);
    const result = await signInWithPasskey();
    if (result.ok) {
      onSignedIn(safeNext(next));
      return;
    }
    setRedirecting(false);
    setError(t(PASSKEY_MESSAGE[result.reason]));
  }

  if (second) {
    const done = () => onSignedIn(safeNext(next));
    // A sign-in that expired starts again from the password, saying why.
    const expired = () => {
      setSecond(null);
      form.resetField("password");
      setError(t("mfa.expired"));
    };
    return second.enrolment ? (
      <MfaEnrolment challenge={second.challenge} onSignedIn={done} onExpired={expired} />
    ) : (
      <MfaStep challenge={second.challenge} onSignedIn={done} onExpired={expired} />
    );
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
        name="email"
        label={t("email")}
        render={(field) => <Input type="email" autoComplete="username" {...field} />}
      />
      <FormField
        control={form.control}
        name="password"
        label={t("password")}
        render={(field) => <Input type="password" autoComplete="current-password" {...field} />}
      />
      <SubmitButton disabled={form.formState.isSubmitting || redirecting}>
        {t("submit")}
      </SubmitButton>
      <Button
        type="button"
        variant="secondary"
        disabled={form.formState.isSubmitting || redirecting}
        onClick={singleSignOn}
      >
        {t("sso.use")}
      </Button>
      {passkeys ? (
        <Button
          type="button"
          variant="secondary"
          disabled={form.formState.isSubmitting || redirecting}
          onClick={passkey}
        >
          {t("passkey.use")}
        </Button>
      ) : null}
      <Link href="/forgot-password" className="text-accent text-sm hover:underline">
        {t("forgot")}
      </Link>
    </Form>
  );
}
