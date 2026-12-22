import { RotateCcw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { appsVerdict } from "../checks/apps";
import { formatRejoin, rejoinSecondsLeft } from "../interview/attempt";
import type { Support } from "../native/brand";
import {
  type AppsToClose,
  type Briefing,
  commands,
  type InterviewSummary,
  isCommandError,
  type StartResult,
} from "../native/commands";
import { Panel, PillButton, ScreenTitle } from "../ui/kit";
import { AppsToQuit, useCheckOnReturn } from "./apps-to-quit";

/** The refusals a rejoin can meet, each with its own message. */
const REJOIN_ERRORS = [
  "resume-limit-reached",
  "interview-already-taken",
  "interview-other-device",
  "interview-in-use",
  "interview-expired",
  "media-unavailable",
  "third-eye-required",
  "apps-open",
] as const;
type RejoinError = (typeof REJOIN_ERRORS)[number] | "unknown";
/** Refusals that end the interview for good; the others (a connection still closing, the phone,
 * a busy service) let the candidate try again. */
const FINAL = [
  "resume-limit-reached",
  "interview-already-taken",
  "interview-other-device",
  "interview-expired",
] as const;

function rejoinError(failure: unknown): RejoinError {
  const code = isCommandError(failure) ? failure.code : "unknown";
  return (REJOIN_ERRORS as readonly string[]).includes(code) ? (code as RejoinError) : "unknown";
}

/**
 * One attempt (C8-9, product owner 2026-11-22): after a crash or a lost connection the
 * candidate rejoins once, within 2 minutes, from this laptop. Nothing is asked again (the
 * checks and the Terms were given at the start): only the running apps must be closed, each named
 * with how to quit it (ADR-0104), then the interview carries on where it was, its clock never
 * stopped.
 */
export function ReconnectScreen({
  interviewId,
  summary,
  support,
  onStarted,
  onBack,
  onError,
}: {
  interviewId: string;
  summary: InterviewSummary | undefined;
  /** Whom to ask about an app that can't be stopped. */
  support: Support;
  onStarted: (start: StartResult) => void;
  onBack: () => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("reconnect");
  // Apps still running hold the rejoin back too (C8-17).
  const [holding, setHolding] = useState<AppsToClose | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<RejoinError | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const tried = useRef(false);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  // A guide only: the laptop's clock may be off, so the server alone says when it's too late.
  const left = summary ? rejoinSecondsLeft(summary, now) : null;

  const rejoin = useCallback(async () => {
    setBusy(true);
    setFailure(null);
    let briefing: Briefing | null = null;
    try {
      briefing = await commands.briefing(interviewId);
      // A test server lets the candidate rejoin with apps open (C8-29).
      if (briefing.app_rules && briefing.open_apps !== "allow") {
        const apps = await commands.appsToClose(briefing.app_rules);
        const closeFirst = appsVerdict(apps) === "close";
        setHolding(closeFirst ? apps : null);
        if (closeFirst) return; // the candidate closes them, then tries again
      }
      onStarted(await commands.start(interviewId));
    } catch (error) {
      onError(error);
      const reason = rejoinError(error);
      setFailure(reason);
      // One opened between our look and the native one: name it as well.
      if (reason === "apps-open" && briefing?.app_rules) {
        const apps = await commands.appsToClose(briefing.app_rules).catch(() => null);
        setHolding(appsVerdict(apps) === "close" ? apps : null);
      }
    } finally {
      setBusy(false);
    }
  }, [interviewId, onError, onStarted]);

  // Rejoining is what the candidate came back for: try at once.
  useEffect(() => {
    if (tried.current) return;
    tried.current = true;
    void rejoin();
  }, [rejoin]);

  const over = failure !== null && (FINAL as readonly string[]).includes(failure);
  // Back from closing them: try again at once, the two minutes are running.
  useCheckOnReturn(() => void rejoin(), holding !== null && !busy && !over);
  return (
    <section className="m-auto grid w-full max-w-xl gap-6" aria-labelledby="reconnect-title">
      <Panel className="grid justify-items-center gap-5 p-10 text-center">
        <RotateCcw className="size-12 text-accent" strokeWidth={1.5} aria-hidden />
        <ScreenTitle
          id="reconnect-title"
          title={over ? t("overTitle") : t("title")}
          lead={over ? t("overBody") : t("lead", { job: summary?.job_title ?? "" })}
          className="justify-items-center"
        />
        {!over && left !== null ? (
          <p className="font-medium tabular-nums" aria-live="polite">
            {t("timeLeft", { time: formatRejoin(left) })}
          </p>
        ) : null}
        {holding && !over ? (
          <section
            aria-label={t("closeApps")}
            className="grid w-full gap-4 rounded-2xl bg-surface-muted p-4 text-left"
          >
            <h2 className="font-semibold text-danger">{t("closeApps")}</h2>
            <AppsToQuit apps={holding} support={support} />
          </section>
        ) : null}
        {failure && !(holding && failure === "apps-open") ? (
          <p className="text-danger" role="alert">
            {t(`errors.${failure}`)}
          </p>
        ) : null}
        {over ? (
          <PillButton onClick={onBack}>{t("back")}</PillButton>
        ) : (
          <PillButton disabled={busy} onClick={() => void rejoin()}>
            {busy ? t("rejoining") : t("rejoin")}
          </PillButton>
        )}
      </Panel>
    </section>
  );
}
