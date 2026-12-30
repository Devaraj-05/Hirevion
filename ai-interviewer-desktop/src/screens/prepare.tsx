import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import { appsVerdict } from "../checks/apps";
import type { SystemCheckPayload } from "../checks/payload";
import { useAppsRecheck } from "../checks/use-apps-recheck";
import { identityAfter, NOT_ASKED } from "../identity/asked";
import {
  type AppsToClose,
  type Briefing,
  commands,
  type IdentityAsked,
  type InterviewSummary,
  isCommandError,
  type StartResult,
} from "../native/commands";
import {
  type Done,
  eyeCheckAsked,
  type PhoneMode,
  readyToStart,
  type StepId,
  steps,
} from "../prepare/steps";
import { Expectations } from "../ui/help";
import { Icon } from "../ui/icons";
import { Button, Notice, Spinner } from "../ui/kit";
import { phoneAfter } from "./consent";
import { type ErrorKey, errorKey } from "./errors";
import { AppsPanel } from "./prepare/apps-panel";
import { ChecksStep } from "./prepare/checks-step";
import { DevicesStep } from "./prepare/devices-step";
import { EyeStep } from "./prepare/eye-step";
import { IdentityStep } from "./prepare/identity-step";
import { LanguageChoice } from "./prepare/language-choice";
import { PhoneStep } from "./prepare/phone-step";
import { bringIntoView, StepPane, StepRail } from "./prepare/step";
import { TermsStep } from "./prepare/terms-step";

const START_ERRORS = [
  "apps-open",
  "third-eye-required",
  "identity-check-missing",
  "media-unavailable",
  "checks-incomplete",
  "consents-missing",
  "interview-not-open",
  "interview-expired",
  "resume-limit-reached",
];

/**
 * Everything before the interview on one page (product owner, 2026-11-16): the steps down the
 * side, the one to do now beside them, and Start at the foot once they are done. The Terms and
 * Conditions come first (C8-43): nothing is checked or shown before the candidate knows what is
 * recorded.
 */
export function PrepareScreen({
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
  const t = useTranslations("prepare");
  const errors = useTranslations("errors");
  const [briefing, setBriefing] = useState<Briefing | null>(null);
  const [loadError, setLoadError] = useState<ErrorKey | null>(null);
  const [done, setDone] = useState<Done>({
    devices: false,
    identity: false,
    checks: false,
    terms: false,
    phone: false,
    eyes: false,
  });
  // What the candidate chose to go without: the folded step says so, never "in place" or "done".
  const [skipped, setSkipped] = useState({ phone: false, eyes: false, identity: false });
  // The photos to take, once the candidate has said yes to them (ADR-0162).
  const [identity, setIdentity] = useState<IdentityAsked>(NOT_ASKED);
  const [phoneMode, setPhoneMode] = useState<PhoneMode>("off");
  const [checkId, setCheckId] = useState("");
  const [consentId, setConsentId] = useState("");
  // A check that failed only on a required third eye waits for the phone step.
  const [recheck, setRecheck] = useState<SystemCheckPayload | null>(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  // Apps opened after the system check, found when Start was refused (C8-42): named here.
  const [startApps, setStartApps] = useState<AppsToClose | null>(null);
  const [lookingAgain, setLookingAgain] = useState(false);
  const startAppsPanel = useRef<HTMLElement>(null);
  const appsShown = startApps !== null;
  useEffect(() => {
    if (appsShown) bringIntoView(startAppsPanel.current);
  }, [appsShown]);

  useEffect(() => {
    commands
      .briefing(interviewId)
      .then((read) => {
        setBriefing(read);
        setPhoneMode(read.third_eye);
        onLanguage(read.language?.code ?? null);
      })
      .catch((failure: unknown) => {
        onError(failure);
        setLoadError(errorKey(failure));
      });
    // A copy of the app the server won't begin with is told so before the steps, not after them.
    commands.appCheck(interviewId).catch(onError);
  }, [interviewId, onError, onLanguage]);

  const finished = useCallback((step: StepId) => setDone((now) => ({ ...now, [step]: true })), []);

  async function start() {
    setStarting(true);
    setStartError(null);
    try {
      onStarted(await commands.start(interviewId, checkId, consentId));
    } catch (failure) {
      onError(failure);
      const code = isCommandError(failure) ? failure.code : "unknown";
      if (code === "third-eye-required") {
        // The server wants a phone the briefing didn't ask for: its step opens.
        setPhoneMode("required");
        setDone((now) => ({ ...now, phone: false }));
      }
      if (code === "identity-check-missing") {
        // The server hasn't got a photo this page thought was there: its step opens again.
        const read = await commands.briefing(interviewId).catch(() => null);
        if (read?.identity_check) setIdentity(read.identity_check);
        setDone((now) => ({ ...now, identity: false }));
      }
      if (code === "consents-missing") {
        // Taken back in the portal, or the text changed, since they answered: asked again, on the
        // notice as it is now.
        setBriefing(await commands.briefing(interviewId).catch(() => briefing));
        setDone((now) => ({ ...now, terms: false }));
      }
      setStartError(START_ERRORS.includes(code) ? code : "unknown");
      if (code === "apps-open") await lookAtStartApps();
    } finally {
      setStarting(false);
    }
  }

  /** The apps that held Start back, to name them above the Start bar; once they're closed the
   * panel goes and the candidate presses Start again. */
  async function lookAtStartApps() {
    const rules = briefing?.app_rules;
    if (!rules) return;
    try {
      const found = await commands.appsToClose(rules);
      if (appsVerdict(found) === "clear") {
        setStartApps(null);
        setStartError(null);
      } else {
        setStartApps(found);
      }
    } catch (failure) {
      console.warn("prepare: the running apps couldn't be checked", failure);
    }
  }

  useAppsRecheck(startApps !== null, lookAtStartApps);

  async function checkStartAppsAgain() {
    setLookingAgain(true);
    try {
      await lookAtStartApps();
    } finally {
      setLookingAgain(false);
    }
  }

  // An approved relaxed-gaze or assistive-technology need takes the eye check away (C8-42).
  const eyes = briefing ? eyeCheckAsked(briefing.accommodations.approved) : true;
  const photos = identity.mode !== "off";
  const order = steps(done, phoneMode, eyes, photos);
  const ready = readyToStart(done, phoneMode, eyes, photos);
  const count = order.filter((step) => step.state === "done").length;

  const phoneStep = phoneMode === "off" ? "optional" : phoneMode;
  const words: Record<StepId, { lead: string; summary: string }> = {
    terms: { lead: t("terms.lead"), summary: t("terms.summary") },
    devices: { lead: t("devices.lead"), summary: t("devices.summary") },
    identity: {
      lead: t("identity.lead"),
      summary: t(skipped.identity ? "identity.summaryOther" : "identity.summary"),
    },
    checks: { lead: t("checks.lead"), summary: t("checks.summary") },
    phone: {
      lead: t(phoneMode === "required" ? "phone.leadRequired" : "phone.leadOptional"),
      summary: t(skipped.phone ? "phone.skipped" : "phone.summary"),
    },
    eyes: { lead: t("eyes.lead"), summary: t(skipped.eyes ? "eyes.skipped" : "eyes.summary") },
  };
  const now = order.find((step) => step.state === "active")?.id;

  return (
    <div className="grid h-full grid-rows-[minmax(0,1fr)_auto]">
      <div className="grid min-h-0 grid-cols-[clamp(13rem,26vw,19rem)_minmax(0,1fr)]">
        <aside className="grid min-h-0 content-start gap-6 overflow-y-auto border-border border-r px-4 py-6">
          <Button variant="quiet" size="sm" className="w-fit gap-1.5 px-3" onClick={onBack}>
            <Icon name="ArrowLeft" />
            {t("back")}
          </Button>
          <div className="grid gap-0.5 px-3">
            <h1 className="font-semibold text-[1.15rem] leading-snug">
              {summary?.job_title ?? t("title")}
            </h1>
            {summary ? (
              <p className="text-muted-foreground">
                {t("minutes", { minutes: summary.duration_minutes })}
              </p>
            ) : null}
          </div>
          {briefing ? (
            <StepRail
              steps={order.map(({ id, state }) => ({
                id,
                state,
                title: t(`${id}.title`),
                summary: words[id].summary,
              }))}
            />
          ) : null}
        </aside>

        <div className="min-h-0 overflow-y-auto bg-surface">
          <div className="mx-auto grid max-w-[54rem] gap-6 px-8 py-8">
            {loadError ? (
              <Notice role="alert" tone="danger">
                {errors(loadError)}
              </Notice>
            ) : null}
            {!briefing && !loadError ? (
              <p role="status" className="flex items-center gap-3 text-muted-foreground">
                <Spinner />
                {t("loading")}
              </p>
            ) : null}
            {startApps ? (
              <AppsPanel
                ref={startAppsPanel}
                apps={startApps}
                checking={lookingAgain}
                onCheckAgain={() => void checkStartAppsAgain()}
                support={support}
              />
            ) : null}
            {briefing && now ? (
              <StepPane
                key={now}
                title={t(`${now}.title`)}
                lead={words[now].lead}
                focus={count > 0}
              >
                {now === "terms" ? (
                  <>
                    {briefing.instructions.length > 0 ? (
                      <section className="grid gap-1.5" aria-label={t("instructions")}>
                        <h3 className="font-semibold">{t("instructions")}</h3>
                        <ul className="grid max-w-[68ch] list-disc gap-1 pl-5">
                          {briefing.instructions.map((line) => (
                            <li key={line}>{line}</li>
                          ))}
                        </ul>
                      </section>
                    ) : null}
                    <LanguageChoice
                      interviewId={interviewId}
                      briefing={briefing}
                      onChosen={(read) => {
                        setBriefing(read);
                        onLanguage(read.language?.code ?? null);
                      }}
                      onError={onError}
                    />
                    <TermsStep
                      // Another language is another text: what was ticked on the first isn't
                      // an answer to it.
                      key={briefing.language?.code}
                      interviewId={interviewId}
                      briefing={briefing}
                      support={support}
                      onAgreed={(id, refused) => {
                        setConsentId(id);
                        setPhoneMode(phoneAfter(briefing, refused));
                        setIdentity(identityAfter(briefing, refused));
                        finished("terms");
                      }}
                      onError={onError}
                    />
                  </>
                ) : null}
                {now === "devices" ? <DevicesStep onDone={() => finished("devices")} /> : null}
                {now === "identity" ? (
                  <IdentityStep
                    interviewId={interviewId}
                    asked={identity}
                    onChanged={setIdentity}
                    onDone={(anotherWay) => {
                      setSkipped((was) => ({ ...was, identity: anotherWay }));
                      finished("identity");
                    }}
                    onError={onError}
                  />
                ) : null}
                {now === "checks" ? (
                  <ChecksStep
                    interviewId={interviewId}
                    thirdEye={phoneMode}
                    appRules={briefing.app_rules ?? null}
                    openApps={briefing.open_apps ?? "close"}
                    support={support}
                    onPassed={(id, payload, waitingForPhone) => {
                      setCheckId(id);
                      setRecheck(waitingForPhone ? payload : null);
                      finished("checks");
                    }}
                    onError={onError}
                  />
                ) : null}
                {now === "phone" ? (
                  <PhoneStep
                    interviewId={interviewId}
                    mode={phoneStep}
                    recheck={recheck}
                    onDone={(id, without) => {
                      setSkipped((was) => ({ ...was, phone: without }));
                      if (id) {
                        setCheckId(id);
                        setRecheck(null);
                      }
                      finished("phone");
                    }}
                    onError={onError}
                  />
                ) : null}
                {now === "eyes" ? (
                  <EyeStep
                    interviewId={interviewId}
                    onDone={(without) => {
                      setSkipped((was) => ({ ...was, eyes: without }));
                      finished("eyes");
                    }}
                  />
                ) : null}
              </StepPane>
            ) : null}
            {briefing && !now ? (
              <StepPane key="ready" title={t("readyTitle")} lead={t("readyLead")} focus>
                <Expectations className="sm:grid-cols-2 sm:gap-x-10" />
              </StepPane>
            ) : null}
          </div>
        </div>
      </div>

      <footer className="flex flex-wrap items-center justify-end gap-x-6 gap-y-2 border-border border-t bg-surface px-6 py-3">
        {startError ? (
          <p role="alert" className="mr-auto min-w-0 flex-1 font-medium text-danger">
            {t(`startErrors.${startError}` as "startErrors.unknown")}
          </p>
        ) : null}
        <p className="text-muted-foreground" role="status">
          {ready ? t("ready") : t("progress", { done: count, total: order.length })}
        </p>
        <Button size="lg" disabled={!ready || starting} onClick={() => void start()}>
          {starting ? t("starting") : t("start")}
        </Button>
      </footer>
    </div>
  );
}
