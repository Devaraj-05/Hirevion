"use client";

import { Button, buttonVariants } from "@hirevion/ui";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { type FormEvent, useEffect, useRef, useState } from "react";
import type { Confirmation } from "./server";

/** The button that makes an application count, and what follows once it does. Without the page's
 * script the browser posts the form itself and comes back to this page. */
export function ConfirmApplication({ token, initial }: { token: string; initial: Confirmation }) {
  const t = useTranslations("careers.confirm");
  const [state, setState] = useState(initial);
  const [sending, setSending] = useState(false);
  const [failed, setFailed] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const address = `/api/v1/careers/confirmations/${encodeURIComponent(token)}`;
  const { job_title: job, company, email } = state;

  // The page changed under the reader: its new heading is read out.
  useEffect(() => {
    if (state !== initial) title.current?.focus();
  }, [state, initial]);

  async function confirm(event: FormEvent) {
    event.preventDefault();
    if (sending) return;
    setSending(true);
    setFailed(false);
    try {
      const response = await fetch(address, {
        method: "POST",
        headers: { accept: "application/json" },
      });
      if (!response.ok) throw new Error(String(response.status));
      setState((await response.json()) as Confirmation);
    } catch {
      setFailed(true);
    }
    setSending(false);
  }

  if (state.state === "waiting") {
    return (
      <form method="post" action={address} onSubmit={confirm} className="grid gap-4">
        <h1 className="font-semibold text-2xl tracking-tight">{t("title")}</h1>
        <div className="grid gap-1">
          <p>{t("text", { job, company, email })}</p>
          {state.filename ? (
            <p className="text-muted-foreground text-sm">{t("file", { file: state.filename })}</p>
          ) : null}
        </div>
        {failed ? (
          <p role="alert" className="text-danger text-sm">
            {t("failed")}
          </p>
        ) : null}
        <div>
          <Button type="submit" aria-disabled={sending}>
            {t("button")}
          </Button>
        </div>
        <p className="text-muted-foreground text-sm">{t("notYou")}</p>
      </form>
    );
  }
  return (
    <div className="grid gap-4">
      <h1 ref={title} tabIndex={-1} className="font-semibold text-2xl tracking-tight outline-none">
        {t("doneTitle")}
      </h1>
      <p>{t(state.state === "repeated" ? "repeatedText" : "doneText", { job, company })}</p>
      <div className="grid gap-2">
        <p>{t("follow")}</p>
        <div>
          {state.account_token ? (
            <Link href={`/invitation/${state.account_token}`} className={buttonVariants()}>
              {t("password")}
            </Link>
          ) : (
            <Link href="/applications" className={buttonVariants({ variant: "secondary" })}>
              {t("signIn")}
            </Link>
          )}
        </div>
      </div>
    </div>
  );
}
