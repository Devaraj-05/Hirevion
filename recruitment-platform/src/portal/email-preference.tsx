"use client";

import { Button } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { changeEmailPreference } from "./api";
import type { EmailPreferenceState } from "./server";

/** Stopping a company's recruiters' emails, or getting them again. */
export function EmailPreference({
  token,
  initial,
}: {
  token: string;
  initial: EmailPreferenceState | null;
}) {
  const t = useTranslations("portal.emails");
  const [state, setState] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [changed, setChanged] = useState(false);
  if (!state) return <p className="text-sm">{t("unknown")}</p>;
  async function change(action: "stop" | "resume") {
    setBusy(true);
    const next = await changeEmailPreference(token, action);
    setBusy(false);
    setFailed(next === null);
    if (next) {
      setState(next);
      setChanged(true);
    }
  }
  const { company, stopped } = state;
  return (
    <div className="grid gap-4 text-sm">
      <p role={changed ? "status" : undefined}>
        {stopped ? t("stopped", { company }) : t("getting", { company })}
      </p>
      <p className="text-muted-foreground">{t("still")}</p>
      {failed ? (
        <p role="alert" className="text-danger">
          {t("failed")}
        </p>
      ) : null}
      <Button
        variant={stopped ? "secondary" : "primary"}
        disabled={busy}
        onClick={() => void change(stopped ? "resume" : "stop")}
      >
        {stopped ? t("resume") : t("stop")}
      </Button>
    </div>
  );
}
