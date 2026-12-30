import { useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { runtimeChecks } from "../../checks/advice";
import type { SupportContact } from "../../checks/app-list";
import { appsVerdict, continueAnyway } from "../../checks/apps";
import { checkCamera } from "../../checks/camera";
import { checkNetwork } from "../../checks/measure-network";
import { checkMicrophone } from "../../checks/microphone";
import { testVoice } from "../../checks/network-media";
import type { SystemCheckPayload } from "../../checks/payload";
import { buildPayload, latestResults, missingMandatory } from "../../checks/payload";
import { shownToCandidate } from "../../checks/shown";
import { playTestTone, speakerResult } from "../../checks/speaker";
import type { CheckResult } from "../../checks/types";
import { useAppsRecheck } from "../../checks/use-apps-recheck";
import { type AppRules, type AppsToClose, commands, type OpenApps } from "../../native/commands";
import { onlyThirdEyeFailed, type ThirdEyeMode } from "../../third-eye/pairing";
import { SupportLine } from "../../ui/help";
import { Icon } from "../../ui/icons";
import { Button, Notice, Spinner } from "../../ui/kit";
import { type ErrorKey, errorKey } from "../errors";
import { AppsPanel } from "./apps-panel";
import { bringIntoView, ResultLine } from "./step";

type Phase = "running" | "speaker" | "submitting" | "apps" | "failed" | "error";

const network = (interviewId: string): Promise<CheckResult> =>
  checkNetwork(interviewId, {
    roundTrip: commands.apiRoundTrip,
    upload: commands.networkUpload,
    room: commands.networkRoom,
    voice: testVoice,
  });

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
 * PRD §29: the native checks run in Rust while the webview checks the camera and the
 * microphone (the candidate says a few words) and measures the connection (about ten seconds,
 * ADR-0110); the candidate confirms the test sound; the API decides from the interview's policy
 * whether the computer passes.
 * Then the running apps (ADR-0046, C8-17): every app found holds the step back until it is
 * closed, and each is named with how to quit it (C8-42). The page looks again by itself while
 * the panel shows, and moves on once they're gone. The first look starts with the check, so its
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
  /** Who to write to when a check keeps failing or an app won't close. */
  support: SupportContact | null;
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
  const [connecting, setConnecting] = useState(false);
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
  const [rechecking, setRechecking] = useState(false);
  const finished = useRef(false);
  // The sound question and the apps to close appear under the results: bring them into view.
  useEffect(() => {
    if (phase === "speaker") bringIntoView(question.current);
    if (phase === "apps" && !checkingApps) bringIntoView(appsPanel.current);
  }, [phase, checkingApps]);

  async function run() {
    try {
      await measure();
    } catch (failure) {
      setListening(false);
      setConnecting(false);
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
    const native = commands.nativeChecks();
    // Beside the camera and the microphone, neither of which uses the connection.
    const connection = network(interviewId);
    const web: CheckResult[] = runtimeChecks(navigator.userAgent);
    web.push(await checkCamera());
    setResults([...web]);
    setListening(true);
    web.push(await checkMicrophone());
    setListening(false);
    setResults([...web]);
    setConnecting(true);
    // Once the microphone has been heard: in a browser this is a question to the candidate
    // (ADR-0164), who can't answer it while speaking.
    const capture = commands.screenCaptureProbe();
    web.push(await connection);
    setConnecting(false);
    const all = [...(await native), await capture, ...web];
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
    setRechecking(true);
    try {
      showApps(await lookAtApps(appRules));
    } finally {
      setRechecking(false);
    }
  }

  function done() {
    const result = passed.current;
    if (!result || finished.current) return;
    finished.current = true;
    onPassed(result.id, result.payload, result.phone);
  }

  const verdict = appsVerdict(apps);
  // While apps hold the step back, look again by itself; a look that fails keeps the list shown.
  useAppsRecheck(phase === "apps" && !checkingApps && verdict === "close", async () => {
    const found = await lookAtApps(appRules);
    if (found !== "failed") showApps(found);
  });
  const shown = shownToCandidate(latestResults(results));
  return (
    <div className="grid gap-5">
      {shown.length > 0 ? (
        <ul className="grid gap-x-10 border-border border-t sm:grid-cols-2" aria-label={t("title")}>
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
        <p role="status" className="flex items-center gap-3">
          <Spinner />
          {listening ? p("speak") : connecting ? p("connection") : p("running")}
        </p>
      ) : null}

      {phase === "speaker" ? (
        <div ref={question} className="grid gap-3">
          <h3 className="font-semibold">{p("speakerQuestion")}</h3>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => void playTestTone().catch(onError)}>
              <Icon name="Speaker" />
              {t("playTone")}
            </Button>
            <Button onClick={() => void finish(true)}>{t("speakerYes")}</Button>
            <Button variant="quiet" onClick={() => void finish(false)}>
              {p("speakerNo")}
            </Button>
          </div>
        </div>
      ) : null}

      {phase === "submitting" ? (
        <p role="status" className="flex items-center gap-3">
          <Spinner />
          {p("saving")}
        </p>
      ) : null}

      {phase === "apps" && checkingApps ? (
        <p role="status" className="flex items-center gap-3">
          <Spinner />
          {p("appsChecking")}
        </p>
      ) : null}

      {phase === "apps" && !checkingApps && apps !== null && verdict !== "clear" ? (
        <AppsPanel
          ref={appsPanel}
          apps={apps}
          checking={rechecking}
          onCheckAgain={() => void checkAppsAgain()}
          onContinue={verdict === "advise" ? done : undefined}
          onContinueTest={continueAnyway(verdict, openApps) ? done : undefined}
          support={support}
        />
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
          <p className="text-[0.95rem] text-muted-foreground">
            {p("stillStuck")} <SupportLine support={support} />
          </p>
          <Button variant="secondary" className="w-fit" onClick={() => void run()}>
            {t("again")}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
