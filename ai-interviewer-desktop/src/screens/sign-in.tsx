import { Input, Label } from "@hirevion/ui";
import { type FormEvent, useId, useState } from "react";
import { useTranslations } from "use-intl";
import { commands, type SignInResult } from "../native/commands";
import { Icon, type IconName } from "../ui/icons";
import { Button, Notice, Panel, ScreenTitle, TextButton } from "../ui/kit";
import { type ErrorKey, errorKey } from "./errors";

const FIELD = "h-11 rounded-[4px] text-base";

/** What the candidate should have at hand; the reasons are in the interview's own steps. */
const NEEDED: readonly { key: "room" | "devices" | "phone" | "time"; icon: IconName }[] = [
  { key: "room", icon: "Light" },
  { key: "devices", icon: "Camera" },
  { key: "phone", icon: "Phone" },
  { key: "time", icon: "Clock" },
];

/** Email and password from the invitation (PRD §28). The API checks the six items. */
export function SignInScreen({
  updateAvailable,
  notice,
  onResult,
}: {
  updateAvailable: boolean;
  notice?: "session-expired" | undefined;
  onResult: (result: SignInResult) => void;
}) {
  const t = useTranslations("signIn");
  const errors = useTranslations("errors");
  const id = useId();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  const [forgot, setForgot] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!email.trim() || !password) return;
    setWorking(true);
    setError(null);
    try {
      onResult(await commands.signIn(email.trim(), password));
    } catch (failure) {
      setError(errorKey(failure));
      setPassword("");
    } finally {
      setWorking(false);
    }
  }

  return (
    <Panel className="m-auto grid w-full max-w-[56rem] md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <form noValidate onSubmit={submit} className="grid content-start gap-6 p-8">
        <ScreenTitle title={t("title")} lead={t("intro")} />
        {notice === "session-expired" ? <Notice>{t("sessionExpired")}</Notice> : null}
        {updateAvailable ? <Notice tone="accent">{t("updateAvailable")}</Notice> : null}
        <div className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-email`}>{t("email")}</Label>
            <Input
              id={`${id}-email`}
              type="email"
              autoComplete="username"
              className={FIELD}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-password`}>{t("password")}</Label>
            <Input
              id={`${id}-password`}
              type="password"
              autoComplete="current-password"
              className={FIELD}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            {/* The invitation's own link resets it: the app opens no browser of its own. */}
            <TextButton
              className="mt-1"
              aria-expanded={forgot}
              aria-controls={`${id}-forgot`}
              onClick={() => setForgot((open) => !open)}
            >
              {t("forgot")}
            </TextButton>
            <div id={`${id}-forgot`} hidden={!forgot}>
              <Notice tone="accent">{t("forgotHow")}</Notice>
            </div>
          </div>
        </div>
        {error ? (
          <Notice role="alert" tone="danger">
            {errors(error)}
          </Notice>
        ) : null}
        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={working || !email.trim() || !password}
        >
          {working ? t("working") : t("submit")}
        </Button>
      </form>

      <section
        aria-labelledby={`${id}-needed`}
        className="grid content-start gap-5 rounded-r-[5px] border-border bg-surface-muted p-8 max-md:border-t md:border-l"
      >
        <h2 id={`${id}-needed`} className="pt-1.5 font-semibold text-[1.05rem]">
          {t("needed.title")}
        </h2>
        <ul className="grid gap-4">
          {NEEDED.map(({ key, icon }) => (
            <li key={key} className="flex gap-3">
              <Icon name={icon} className="mt-0.5 text-muted-foreground" />
              <span>{t(`needed.${key}`)}</span>
            </li>
          ))}
        </ul>
      </section>
    </Panel>
  );
}

/** The emailed code a new device needs (one-time code, org setting; contract candidate-auth). */
export function CodeScreen({
  challengeId,
  sentTo,
  onResult,
  onBack,
}: {
  challengeId: string;
  sentTo: string;
  onResult: (result: SignInResult) => void;
  onBack: () => void;
}) {
  const t = useTranslations("code");
  const errors = useTranslations("errors");
  const id = useId();
  const [code, setCode] = useState("");
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  const [resent, setResent] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!/^\d{6}$/.test(code)) return;
    setWorking(true);
    setError(null);
    try {
      onResult(await commands.verifyCode(challengeId, code));
    } catch (failure) {
      const key = errorKey(failure);
      if (key === "otp-attempts-exceeded") onBack();
      setError(key);
    } finally {
      setWorking(false);
    }
  }

  async function resend() {
    setError(null);
    try {
      await commands.resendCode(challengeId);
      setResent(true);
    } catch (failure) {
      setError(errorKey(failure));
    }
  }

  return (
    <Panel className="m-auto w-full max-w-[29rem] p-8">
      <form noValidate onSubmit={submit} className="grid gap-6">
        <ScreenTitle title={t("title")} lead={t("intro", { sentTo })} />
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-code`}>{t("label")}</Label>
          <Input
            id={`${id}-code`}
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            className={`${FIELD} font-medium text-xl tabular-nums tracking-[0.35em]`}
            value={code}
            onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
          />
        </div>
        {error ? (
          <Notice role="alert" tone="danger">
            {errors(error)}
          </Notice>
        ) : null}
        {resent && !error ? <Notice tone="success">{t("resent")}</Notice> : null}
        <Button type="submit" size="lg" className="w-full" disabled={working || code.length !== 6}>
          {t("submit")}
        </Button>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          <TextButton onClick={() => void resend()}>{t("resend")}</TextButton>
          <TextButton onClick={onBack}>{t("back")}</TextButton>
        </div>
      </form>
    </Panel>
  );
}
