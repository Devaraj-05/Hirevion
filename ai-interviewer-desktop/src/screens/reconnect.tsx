import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import { appsVerdict } from "../checks/apps";
import { useAppsRecheck } from "../checks/use-apps-recheck";
import { formatRejoin, rejoinSecondsLeft } from "../interview/attempt";
import {
  type AppRules,
  type AppsToClose,
  commands,
  type InterviewSummary,
  isCommandError,
  type StartResult,
} from "../native/commands";
import { SupportLine } from "../ui/help";
import { Icon } from "../ui/icons";
import { Button, Notice, Panel, ScreenTitle } from "../ui/kit";
import { AppsPanel } from "./prepare/apps-panel";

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
 * checks and the Terms were given at the start): only the apps the interview forbids must be
 * closed, then the interview carries on where it was, its clock never stopped. Apps still
 * running hold the rejoin back (C8-17): they're named (C8-42), looked at again by themselves,
 * and the rejoin goes on as soon as they're closed, because the minutes are short.
 */
export function ReconnectScreen({
  interviewId,
  summary,
  support,
  onLanguage,
  onStarted,
  onBack,
  onError,
}: {
  interviewId: string;
  summary: InterviewSummary | undefined;
  /** Who to write to when an app won't close. */
  support: SupportContact | null;
  /** The language the interview is held in: the app follows it. */
  onLanguage: (code: string | null) => void;
  onStarted: (start: StartResult) => void;
  onBack: () => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("reconnect");
  const [apps, setApps] = useState<AppsToClose | null>(null);
  const rules = useRef<AppRules | null>(null);
  const [lookingAgain, setLookingAgain] = useState(false);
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
    try {
      const briefing = await commands.briefing(interviewId);
      onLanguage(briefing.language?.code ?? null);
      // A test server lets the candidate rejoin with apps open (C8-29).
      if (briefing.app_rules && briefing.open_apps !== "allow") {
        rules.current = briefing.app_rules;
        const found = await commands.appsToClose(briefing.app_rules);
        const closeFirst = appsVerdict(found) === "close";
        setApps(closeFirst ? found : null);
        if (closeFirst) return; // the candidate closes them; the page notices and rejoins
      }
      onStarted(await commands.start(interviewId));
    } catch (error) {
      onError(error);
      const code = rejoinError(error);
      setFailure(code);
      // Start looked again and found an app opened meanwhile: name it too.
      if (code === "apps-open" && rules.current) {
        const found = await commands.appsToClose(rules.current).catch(() => null);
        if (found && appsVerdict(found) === "close") setApps(found);
      }
    } finally {
      setBusy(false);
    }
  }, [interviewId, onError, onLanguage, onStarted]);

  /** Looks at the apps again; once they're all closed, rejoins at once. */
  const lookAgain = useCallback(async () => {
    if (!rules.current) return;
    try {
      const found = await commands.appsToClose(rules.current);
      if (appsVerdict(found) === "clear") {
        setApps(null);
        await rejoin();
      } else {
        setApps(found);
      }
    } catch (failure) {
      console.warn("rejoin: the running apps couldn't be checked", failure);
    }
  }, [rejoin]);

  useAppsRecheck(apps !== null && !busy, lookAgain);

  // Rejoining is what the candidate came back for: try at once.
  useEffect(() => {
    if (tried.current) return;
    tried.current = true;
    void rejoin();
  }, [rejoin]);

  const over = failure !== null && (FINAL as readonly string[]).includes(failure);
  return (
    <section className="m-auto grid w-full max-w-xl gap-6" aria-labelledby="reconnect-title">
      <Panel className="grid justify-items-start gap-5 p-8">
        <ScreenTitle
          id="reconnect-title"
          title={over ? t("overTitle") : t("title")}
          lead={over ? t("overBody") : t("lead", { job: summary?.job_title ?? "" })}
        />
        {/* Not a live region: a countdown read out every second would drown everything else. */}
        {!over && left !== null ? (
          <p className="flex items-center gap-2 font-medium tabular-nums">
            <Icon name="Clock" />
            {t("timeLeft", { time: formatRejoin(left) })}
          </p>
        ) : null}
        {failure ? (
          <Notice role="alert" tone="danger" className="w-full">
            {t(`errors.${failure}`)}
          </Notice>
        ) : null}
        {apps && !over ? (
          <AppsPanel
            apps={apps}
            rejoining
            checking={lookingAgain}
            onCheckAgain={() => {
              setLookingAgain(true);
              void lookAgain().finally(() => setLookingAgain(false));
            }}
            support={support}
            className="w-full"
          />
        ) : null}
        {over ? (
          <>
            <p className="text-[0.95rem] text-muted-foreground">
              <SupportLine support={support} />
            </p>
            <Button onClick={onBack}>{t("back")}</Button>
          </>
        ) : (
          <Button size="lg" disabled={busy} onClick={() => void rejoin()}>
            {busy ? t("rejoining") : t("rejoin")}
          </Button>
        )}
      </Panel>
    </section>
  );
}
