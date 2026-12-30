"use client";

import { Button, Checkbox, Input, Label } from "@hirevion/ui";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import {
  agreeToTexts,
  confirmTexts,
  stopTexts,
  type TextAgreement,
  type TextProblem,
  type TextResult,
} from "./api";

/**
 * Texts about the candidate's interviews, by SMS or WhatsApp, only if they want them (audit Q113;
 * ADR-0153): they read what they agree to, give a number, and prove it with the code that comes.
 * Stopping is one press, without a question.
 */
export function TextMessages({ channels: first }: { channels: TextAgreement[] }) {
  const [channels, setChannels] = useState(first);
  return (
    <div className="grid gap-6">
      {channels.map((channel) => (
        <Channel key={channel.channel} state={channel} onChange={setChannels} />
      ))}
    </div>
  );
}

function Channel({
  state,
  onChange,
}: {
  state: TextAgreement;
  onChange: (channels: TextAgreement[]) => void;
}) {
  const t = useTranslations("portal.texts");
  const format = useFormatter();
  const id = useId();
  const [working, setWorking] = useState(false);
  const [problem, setProblem] = useState<TextProblem | "agree" | null>(null);
  const [told, setTold] = useState<"agreed" | "stopped" | null>(null);
  const [again, setAgain] = useState(false);

  async function run(call: () => Promise<TextResult>, said?: "agreed" | "stopped") {
    setProblem(null);
    setTold(null);
    setWorking(true);
    const result = await call();
    setWorking(false);
    if (!result.ok) {
      setProblem(result.reason);
      return;
    }
    setAgain(false);
    if (said) setTold(said);
    onChange(result.channels);
  }

  const stop = () => void run(() => stopTexts(state.channel), "stopped");
  return (
    <section aria-labelledby={id} className="surface-card grid gap-4 bg-surface p-5 text-sm">
      <h2 id={id} className="font-semibold text-[1.0625rem]">
        {t(`channels.${state.channel}`)}
      </h2>
      <p role="status" className="font-medium empty:hidden">
        {told ? t(`told.${told}`) : null}
      </p>
      {state.agreed && state.number ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="grid gap-1">
            <p>{t("getting", { number: state.number })}</p>
            {state.agreed_at ? (
              <p className="text-muted-foreground text-xs">
                {t("since", {
                  date: format.dateTime(new Date(state.agreed_at), { dateStyle: "long" }),
                })}
              </p>
            ) : null}
          </div>
          <Button variant="secondary" disabled={working} onClick={stop}>
            {t("stop")}
          </Button>
        </div>
      ) : state.code_sent_to && !again ? (
        <CodeForm
          to={state.code_sent_to}
          working={working}
          onCode={(code) => void run(() => confirmTexts(state.channel, code), "agreed")}
          onAgain={() => {
            setProblem(null);
            setAgain(true);
          }}
        />
      ) : state.offered ? (
        <AgreeForm
          wording={state.wording}
          working={working}
          onRefused={() => setProblem("agree")}
          onAgree={(number) => void run(() => agreeToTexts(state.channel, number))}
        />
      ) : (
        <p>{t("notOffered")}</p>
      )}
      {problem ? (
        <p role="alert" className="text-danger">
          {t(`problems.${problem}`)}
        </p>
      ) : null}
    </section>
  );
}

function AgreeForm({
  wording,
  working,
  onRefused,
  onAgree,
}: {
  wording: string;
  working: boolean;
  onRefused: () => void;
  onAgree: (number: string) => void;
}) {
  const t = useTranslations("portal.texts");
  const id = useId();
  const [number, setNumber] = useState("");
  const [agreed, setAgreed] = useState(false);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (agreed) onAgree(number.trim());
    else onRefused();
  }
  return (
    <form method="post" noValidate onSubmit={submit} className="grid gap-4">
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-number`}>{t("number")}</Label>
        <Input
          id={`${id}-number`}
          type="tel"
          autoComplete="tel"
          value={number}
          maxLength={30}
          aria-describedby={`${id}-hint`}
          className="max-w-xs"
          onChange={(event) => setNumber(event.target.value)}
        />
        <p id={`${id}-hint`} className="text-muted-foreground text-xs">
          {t("numberHint")}
        </p>
      </div>
      <div className="flex items-start gap-2">
        <Checkbox
          id={`${id}-agree`}
          checked={agreed}
          onCheckedChange={(checked) => setAgreed(checked === true)}
        />
        {/* The words come from the server, which keeps them with the answer. */}
        <Label htmlFor={`${id}-agree`} className="max-w-prose font-normal leading-snug">
          {wording}
        </Label>
      </div>
      <div>
        <Button type="submit" disabled={working || number.trim().length < 5}>
          {t("sendCode")}
        </Button>
      </div>
    </form>
  );
}

function CodeForm({
  to,
  working,
  onCode,
  onAgain,
}: {
  to: string;
  working: boolean;
  onCode: (code: string) => void;
  onAgain: () => void;
}) {
  const t = useTranslations("portal.texts");
  const id = useId();
  const [code, setCode] = useState("");
  const digits = code.replace(/\D/g, "");
  function submit(event: FormEvent) {
    event.preventDefault();
    if (digits.length === 6) onCode(digits);
  }
  return (
    <form method="post" noValidate onSubmit={submit} className="grid gap-4">
      <div className="grid gap-1.5">
        <Label htmlFor={id}>{t("code", { number: to })}</Label>
        <Input
          id={id}
          inputMode="numeric"
          autoComplete="one-time-code"
          value={code}
          maxLength={12}
          aria-describedby={`${id}-hint`}
          className="max-w-40"
          onChange={(event) => setCode(event.target.value)}
        />
        <p id={`${id}-hint`} className="text-muted-foreground text-xs">
          {t("codeHint")}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={working || digits.length !== 6}>
          {t("confirm")}
        </Button>
        <Button type="button" variant="ghost" disabled={working} onClick={onAgain}>
          {t("otherNumber")}
        </Button>
      </div>
    </form>
  );
}
