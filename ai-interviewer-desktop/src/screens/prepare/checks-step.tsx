import { Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { appsVerdict, continueAnyway } from "../../checks/apps";
import { checkCamera } from "../../checks/camera";
import { checkMicrophone } from "../../checks/microphone";
import { networkResult } from "../../checks/network";
import type { SystemCheckPayload } from "../../checks/payload";
import { buildPayload, missingMandatory } from "../../checks/payload";
import { shownToCandidate } from "../../checks/shown";
import { playTestTone, speakerResult } from "../../checks/speaker";
import { webview2Result } from "../../checks/thresholds";
import type { CheckResult } from "../../checks/types";
import type { Support } from "../../native/brand";
import { type AppRules, type AppsToClose, commands, type OpenApps } from "../../native/commands";
import { onlyThirdEyeFailed, type ThirdEyeMode } from "../../third-eye/pairing";
import { Notice, PillButton } from "../../ui/kit";
import { AppsToQuit, useCheckOnReturn } from "../apps-to-quit";
import { type ErrorKey, errorKey } from "../errors";
import { ResultLine, showAboveBar } from "./step";

type Phase = "running" | "speaker" | "submitting" | "apps" | "failed" | "error";

async function nativeResults(): Promise<CheckResult[]> {
  const [native, capture] = await Promise.all([
    commands.nativeChecks(),
    commands.screenCaptureProbe(),
  ]);
  return [...native, capture];
}

async function network(): Promise<CheckResult> {
  try {
    return networkResult((await commands.apiRoundTrip()).rtt_ms);
  } catch {
    return networkResult(null);
  }
}

type AppsLook = AppsToClose | "failed" | null;

/** How long an early look at the apps stays good: the candidate may open one meanwhile. */
const APPS_FRESH_MS = 10_000;

/** The running apps `rules` block and the other open ones; null when apps aren't checked. */
async function lookAtApps(rules: AppRules | null): Promise<AppsLook> {
  if (!rules) return null;
  try {
    return await commands.appsToClose(rules);
  } catch (failure) {
    console.warn("prepare: the running apps couldn't be checked", failure);
    return "failed";
  }
}

/**
 * Step 2, PRD §29: the native checks run in Rust while the webview checks the camera, the
 * microphone (the candidate says a few words) and the network; the candidate confirms the
 * test sound; the API decides from the interview's policy whether the computer passes.
 * Then the running apps (ADR-0046, ADR-0074): every one found must be closed before the step is
 * done, and each is named with how to quit it (ADR-0104). The look starts with the check, so its
 * few seconds pass while the candidate answers the sound question.
 */
export function ChecksStep({
  interviewId,
  thirdEye,
  appRules,
  openApps,
  support,
  onPassed,
  onError,
}: {
  interviewId: string;
  thirdEye: ThirdEyeMode;
  appRules: AppRules | null;
  /** The server's word on open apps (C8-29): `allow` (a test server) lets the candidate go on
   * with them open; the native start command follows the same briefing. */
  openApps: OpenApps;
  /** Whom to ask about an app that can't be stopped. */
  support: Support;
  /** `waitingForPhone`: it failed only on a required third eye, which the phone step sets up
   * and then sends this check again. */
  onPassed: (systemCheckId: string, payload: SystemCheckPayload, waitingForPhone: boolean) => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("checks");
  const p = useTranslations("prepare.checks");
  const errors = useTranslations("errors");
  const [phase, setPhase] = useState<Phase>("running");
  const [results, setResults] = useState<CheckResult[]>([]);
  const [listening, setListening] = useState(false);
  const [failed, setFailed] = useState<string[]>([]);
  const [error, setError] = useState<ErrorKey | null>(null);
  const appVersion = useRef("unknown");
  const started = useRef(false);
  const question = useRef<HTMLDivElement>(null);
  const appsPanel = useRef<HTMLElement>(null);
  const looking = useRef<{ at: number; look: Promise<AppsLook> } | null>(null);
  const passed = useRef<{ id: string; payload: SystemCheckPayload; phone: boolean } | null>(null);
  const [apps, setApps] = useState<AppsLook>(null);
  const [checkingApps, setCheckingApps] = useState(false);
  // The sound question and the apps to close appear under the results: bring them into view.
  useEffect(() => {
    if (phase === "speaker") showAboveBar(question.current);
    if (phase === "apps" && !checkingApps) showAboveBar(appsPanel.current);
  }, [phase, checkingApps]);

  async function run() {
    try {
      await measure();
    } catch (failure) {
      setListening(false);
      onError(failure);
      setError(errorKey(failure));
      setPhase("error");
    }
  }

  async function measure() {
    setPhase("running");
    setError(null);
    setFailed([]);
    setResults([]);
    looking.current = { at: Date.now(), look: lookAtApps(appRules) };
    const info = await commands.appInfo().catch(() => null);
    appVersion.current = info?.version ?? "unknown";
    const native = nativeResults();
    const web: CheckResult[] = [webview2Result(navigator.userAgent), await network()];
    setResults([...web]);
    web.push(await checkCamera());
    setResults([...web]);
    setListening(true);
    web.push(await checkMicrophone());
    setListening(false);
    const all = [...(await native), ...web];
    setResults(all);
    setPhase("speaker");
  }

  // The check starts by itself when the step opens (development's double mount runs it once).
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void run();
  });

  async function finish(heardTone: boolean) {
    const all = [...results, speakerResult(heardTone)];
    setResults(all);
    setPhase("submitting");
    const payload = buildPayload({ appVersion: appVersion.current, native: all, web: [] });
    try {
      const submitted = await commands.submitChecks(interviewId, payload);
      if (submitted.passed) {
        await afterChecks(submitted.id, payload, false);
        return;
      }
      if (thirdEye === "required" && onlyThirdEyeFailed(submitted.failed_mandatory)) {
        await afterChecks(submitted.id, payload, true);
        return;
      }
      setFailed(submitted.failed_mandatory);
      setPhase("failed");
    } catch (failure) {
      onError(failure);
      setFailed(missingMandatory(payload.results));
      setError(errorKey(failure));
      setPhase("error");
    }
  }

  /** The computer passed: on to the running apps. */
  async function afterChecks(id: string, payload: SystemCheckPayload, phone: boolean) {
    passed.current = { id, payload, phone };
    setPhase("apps");
    setCheckingApps(true);
    const early = looking.current;
    const fresh = early && Date.now() - early.at < APPS_FRESH_MS;
    let found = await (fresh ? early.look : lookAtApps(appRules));
    // A look that didn't work is tried once more before the candidate is asked to close apps
    // themselves (C8-17).
    if (found === "failed") found = await lookAtApps(appRules);
    showApps(found);
  }

  function showApps(found: AppsLook) {
    setCheckingApps(false);
    setApps(found);
    if (appsVerdict(found) === "clear") done();
  }

  async function checkAppsAgain() {
    if (checkingApps) return;
    setCheckingApps(true);
    showApps(await lookAtApps(appRules));
  }

  function done() {
    const result = passed.current;
    passed.current = null; // a look still under way can't finish the step twice
    if (result) onPassed(result.id, result.payload, result.phone);
  }

  const verdict = appsVerdict(apps);
  const holding = phase === "apps" && verdict !== "clear";
  useCheckOnReturn(() => void checkAppsAgain(), holding && !checkingApps);
  const shown = shownToCandidate(
    buildPayload({ appVersion: "", native: results, web: [] }).results,
  );
  return (
    <div className="grid gap-5">
      {shown.length > 0 ? (
        <ul className="grid gap-x-8 sm:grid-cols-2" aria-label={t("title")}>
          {shown.map((result) => (
            <ResultLine
              key={result.check}
              tone={result.status === "skipped" ? "pending" : result.status}
              label={t(`names.${result.check}` as "names.camera")}
              word={t(`statuses.${result.status}`)}
              detail={result.status === "pass" ? null : (result.detail ?? result.value ?? null)}
            />
          ))}
        </ul>
      ) : null}

      {phase === "running" ? (
        <p role="status" className="text-[0.92rem] text-muted-foreground">
          {listening ? p("speak") : p("running")}
        </p>
      ) : null}

      {phase === "speaker" ? (
        <div ref={question} className="grid scroll-mb-28 gap-3 rounded-2xl bg-surface-muted p-4">
          <p className="font-medium">{p("speakerQuestion")}</p>
          <div className="flex flex-wrap gap-2">
            <PillButton variant="secondary" onClick={() => void playTestTone()}>
              <Volume2 aria-hidden />
              {t("playTone")}
            </PillButton>
            <PillButton onClick={() => void finish(true)}>{t("speakerYes")}</PillButton>
            <PillButton variant="quiet" onClick={() => void finish(false)}>
              {p("speakerNo")}
            </PillButton>
          </div>
        </div>
      ) : null}

      {phase === "submitting" ? (
        <p role="status" className="text-[0.92rem] text-muted-foreground">
          {p("saving")}
        </p>
      ) : null}

      {phase === "apps" && checkingApps && !holding ? (
        <p role="status" className="text-[0.92rem] text-muted-foreground">
          {p("appsChecking")}
        </p>
      ) : null}

      {holding ? (
        <section
          ref={appsPanel}
          aria-label={verdict === "close" ? p("appsCloseTitle") : p("appsAdviseTitle")}
          className="grid scroll-mb-28 gap-4 rounded-2xl bg-surface-muted p-4"
        >
          <div className="grid gap-1">
            <p className={verdict === "close" ? "font-semibold text-danger" : "font-semibold"}>
              {verdict === "close" ? p("appsCloseTitle") : p("appsAdviseTitle")}
            </p>
            <p className="text-[0.9rem] text-muted-foreground">
              {apps === "failed" ? p("appsFailed") : p("appsCloseLead")}
            </p>
          </div>
          {apps !== null && apps !== "failed" ? <AppsToQuit apps={apps} support={support} /> : null}
          <div className="flex flex-wrap gap-2">
            <PillButton aria-busy={checkingApps} onClick={() => void checkAppsAgain()}>
              {checkingApps ? p("appsCheckingShort") : p("appsAgain")}
            </PillButton>
            {verdict === "advise" ? (
              <PillButton variant="secondary" onClick={done}>
                {p("appsContinue")}
              </PillButton>
            ) : null}
            {continueAnyway(verdict, openApps) ? (
              <PillButton variant="quiet" onClick={done}>
                {p("appsContinueTest")}
              </PillButton>
            ) : null}
          </div>
        </section>
      ) : null}

      {phase === "failed" || phase === "error" ? (
        <div className="grid gap-3">
          <Notice role="alert" tone="danger">
            {error
              ? errors(error)
              : p("mustFix", {
                  items: failed.map((check) => t(`names.${check}` as "names.camera")).join(", "),
                })}
          </Notice>
          <PillButton variant="secondary" className="w-fit" onClick={() => void run()}>
            {t("again")}
          </PillButton>
        </div>
      ) : null}
    </div>
  );
}
