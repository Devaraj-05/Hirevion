"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Dialog, DialogContent, Form, FormField, Input } from "@hirevion/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { createContext, type ReactNode, useCallback, useContext, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { startSsoStepUp, stepUp } from "@/auth/api";
import { confirmWithPasskey } from "@/auth/passkeys";
import type { SignInMethods } from "@/auth/permissions";
import { z } from "@/config/zod";

/**
 * Step-up (ADR-0014): role changes, invitations and other sensitive changes are refused with
 * `step-up-required` unless the password was confirmed in the last few minutes. `useStepUp()`
 * wraps such a call: on that refusal it asks for the password, then tries the call once more.
 * Someone who signs in with single sign-on (ADR-0087) can confirm there instead: the browser goes
 * to their organisation's sign-in and comes back to this page, where they make the change again.
 */

type WithStepUp = <T>(call: () => Promise<T>) => Promise<T>;

interface Pending {
  confirmed: () => void;
  cancelled: () => void;
}

const StepUpContext = createContext<WithStepUp | null>(null);

export function useStepUp(): WithStepUp {
  const withStepUp = useContext(StepUpContext);
  if (!withStepUp) throw new Error("useStepUp needs a StepUpProvider");
  return withStepUp;
}

const PASSWORD_ONLY: SignInMethods = { password: true, sso: false };

function navigate(target: string): void {
  window.location.assign(target);
}

export function StepUpProvider({
  children,
  methods = PASSWORD_ONLY,
  onRedirect = navigate,
}: {
  children: ReactNode;
  methods?: SignInMethods | undefined;
  /** Navigation to the provider, injectable for tests. */
  onRedirect?: (target: string) => void;
}) {
  const [pending, setPending] = useState<Pending | null>(null);

  const withStepUp = useCallback<WithStepUp>(async (call) => {
    try {
      return await call();
    } catch (error) {
      if (!isApiProblem(error) || error.code !== "step-up-required") throw error;
      await new Promise<void>((resolve, reject) =>
        setPending({ confirmed: resolve, cancelled: () => reject(error) }),
      );
      return await call();
    }
  }, []);

  return (
    <StepUpContext.Provider value={withStepUp}>
      {children}
      {pending ? (
        <StepUpDialog
          methods={methods}
          onRedirect={onRedirect}
          onConfirmed={() => {
            pending.confirmed();
            setPending(null);
          }}
          onCancelled={() => {
            pending.cancelled();
            setPending(null);
          }}
        />
      ) : null}
    </StepUpContext.Provider>
  );
}

function StepUpDialog({
  methods,
  onRedirect,
  onConfirmed,
  onCancelled,
}: {
  methods: SignInMethods;
  onRedirect: (target: string) => void;
  onConfirmed: () => void;
  onCancelled: () => void;
}) {
  const t = useTranslations("stepUp");
  const schema = useMemo(
    () => z.object({ password: z.string().min(1, t("passwordRequired")) }),
    [t],
  );
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { password: "" },
  });
  const [failure, setFailure] = useState<string | null>(null);
  const [redirecting, setRedirecting] = useState(false);
  // Without a password that works: single sign-on, a passkey (D4-5, ADR-0102), or both.
  const ssoOnly = !methods.password && (methods.sso || methods.passkey === true);

  async function singleSignOn() {
    setFailure(null);
    setRedirecting(true);
    const result = await startSsoStepUp(`${window.location.pathname}${window.location.search}`);
    if (result.ok) {
      onRedirect(result.redirectUrl);
      return;
    }
    setRedirecting(false);
    setFailure(t("ssoUnavailable"));
  }

  const ssoButton = methods.sso ? (
    <Button
      type="button"
      variant={ssoOnly ? "primary" : "secondary"}
      disabled={redirecting}
      onClick={singleSignOn}
    >
      {t("sso")}
    </Button>
  ) : null;

  async function passkey() {
    setFailure(null);
    setRedirecting(true);
    const result = await confirmWithPasskey();
    setRedirecting(false);
    if (result.ok) {
      onConfirmed();
    } else if (result.reason === "cancelled") {
      setFailure(t("passkeyCancelled"));
    } else if (result.reason === "sso") {
      setFailure(t("ssoRequired"));
    } else {
      setFailure(t("passkeyFailed"));
    }
  }

  const passkeyButton = methods.passkey ? (
    <Button
      type="button"
      variant={ssoOnly && !methods.sso ? "primary" : "secondary"}
      disabled={redirecting}
      onClick={passkey}
    >
      {t("passkey")}
    </Button>
  ) : null;

  async function submit(values: z.infer<typeof schema>) {
    setFailure(null);
    const result = await stepUp(values.password);
    if (result.ok) {
      onConfirmed();
    } else if (result.reason === "sso") {
      setFailure(t("ssoRequired"));
    } else if (result.reason === "wrong") {
      form.setError("password", { message: t("wrong") });
    } else if (result.reason === "locked") {
      setFailure(
        result.retryAfter === null
          ? t("lockedSoon")
          : t("locked", { minutes: Math.max(1, Math.ceil(result.retryAfter / 60)) }),
      );
    } else {
      setFailure(t("unavailable"));
    }
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancelled())}>
      <DialogContent
        title={ssoOnly ? t("ssoTitle") : t("title")}
        description={
          ssoOnly ? t(methods.sso ? "ssoDescription" : "passkeyDescription") : t("description")
        }
        closeLabel={t("close")}
      >
        {ssoOnly ? (
          <div className="flex flex-col gap-3">
            {failure ? (
              <p role="alert" className="text-danger text-sm">
                {failure}
              </p>
            ) : null}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onCancelled}>
                {t("cancel")}
              </Button>
              {ssoButton}
              {passkeyButton}
            </div>
          </div>
        ) : (
          <Form form={form} onSubmit={submit}>
            <FormField
              control={form.control}
              name="password"
              label={t("password")}
              render={(field) => (
                <Input type="password" autoComplete="current-password" autoFocus {...field} />
              )}
            />
            {failure ? (
              <p role="alert" className="text-danger text-sm">
                {failure}
              </p>
            ) : null}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onCancelled}>
                {t("cancel")}
              </Button>
              {ssoButton}
              {passkeyButton}
              <Button type="submit" disabled={form.formState.isSubmitting || redirecting}>
                {t("confirm")}
              </Button>
            </div>
          </Form>
        )}
      </DialogContent>
    </Dialog>
  );
}
