import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import { commands, type ReleaseState } from "../native/commands";
import { SupportLine } from "../ui/help";
import { Icon } from "../ui/icons";
import { Button, Notice, Panel, ScreenTitle, Spinner } from "../ui/kit";
import {
  applyProgress,
  failureReason,
  isBusy,
  outcomeState,
  progressPercent,
  type UpdateState,
} from "./update";

/** Launch → version check (PRD §26): an outdated app stops here (contract candidate-auth). */
export function LaunchScreen({ onChecked }: { onChecked: (release: ReleaseState) => void }) {
  const t = useTranslations("launch");
  const [offline, setOffline] = useState(false);

  const check = useCallback(async () => {
    setOffline(false);
    try {
      onChecked(await commands.releaseCheck());
    } catch {
      setOffline(true);
    }
  }, [onChecked]);

  useEffect(() => {
    void check();
  }, [check]);

  return (
    <div className="m-auto w-full max-w-[29rem]">
      {offline ? (
        <Panel className="grid justify-items-start gap-5 p-8">
          <div role="alert" className="grid gap-1.5">
            <h1 className="flex items-center gap-2.5 font-semibold text-[1.35rem] leading-tight">
              <Icon name="WifiOff" className="size-6" />
              {t("offlineTitle")}
            </h1>
            <p className="text-muted-foreground">{t("offline")}</p>
          </div>
          <Button onClick={() => void check()}>{t("retry")}</Button>
        </Panel>
      ) : (
        <p role="status" className="flex items-center justify-center gap-3 text-muted-foreground">
          <Spinner />
          {t("checking")}
        </p>
      )}
    </div>
  );
}

/**
 * The update gate (PRD §26, master plan §6.4 step 2): "Update now" checks for the signed
 * release, downloads and installs it, and Windows restarts the app on the new version. The
 * download link stays as a fallback for a computer that can't update in place. A copy of the app
 * the server can't tell is ours (ADR-0115) isn't told to update but to install the app again.
 */
export function UpdateRequiredScreen({
  reason,
  support,
  minimumVersion,
  downloadUrl,
}: {
  reason: "outdated" | "not-verified";
  support: SupportContact | null;
  minimumVersion: string | null;
  downloadUrl: string | null;
}) {
  const t = useTranslations("update");
  const [state, setState] = useState<UpdateState>({ step: "idle" });
  const busy = isBusy(state);
  const foreign = reason === "not-verified";
  // Each attempt has a number, so progress from an earlier attempt can't touch a later one.
  const attempt = useRef(0);

  async function update() {
    const mine = ++attempt.current;
    const current = () => attempt.current === mine;
    setState({ step: "checking" });
    try {
      const outcome = await commands.updateInstall((progress) => {
        if (current()) setState((previous) => applyProgress(previous, progress));
      });
      if (current()) setState(outcomeState(outcome.status));
    } catch (error) {
      if (current()) setState({ step: "failed", reason: failureReason(error) });
    }
  }

  const percent =
    state.step === "downloading" ? progressPercent(state.downloaded, state.total) : null;
  return (
    <section className="m-auto w-full max-w-lg" aria-labelledby="update-title">
      <Panel className="grid gap-6 p-8">
        <ScreenTitle
          id="update-title"
          title={t(foreign ? "foreignTitle" : "title")}
          lead={
            foreign
              ? t("foreignBody")
              : minimumVersion
                ? t("body", { version: minimumVersion })
                : t("bodyNoVersion")
          }
        />
        {busy ? (
          <div className="grid gap-2" role="status" aria-live="polite">
            <p>
              {state.step === "checking" ? t("checking") : null}
              {state.step === "downloading"
                ? percent === null
                  ? t("downloadingUnknown")
                  : t("downloading", { percent })
                : null}
              {state.step === "installing" ? t("installing") : null}
            </p>
            {state.step === "downloading" && percent !== null ? (
              <progress
                className="h-1.5 w-full accent-accent"
                max={100}
                value={percent}
                aria-label={t("progress")}
              />
            ) : null}
          </div>
        ) : null}
        {state.step === "up-to-date" ? <Notice role="alert">{t("upToDate")}</Notice> : null}
        {state.step === "restart" ? (
          <Notice role="alert" tone="success">
            {t("restart")}
          </Notice>
        ) : null}
        {state.step === "failed" ? (
          <Notice role="alert" tone="danger">
            {t(`errors.${state.reason}`)}
          </Notice>
        ) : null}
        <div className="flex flex-wrap items-center gap-3">
          {foreign ? null : (
            <Button disabled={busy || state.step === "restart"} onClick={() => void update()}>
              {t(state.step === "failed" ? "retry" : "now")}
            </Button>
          )}
          {downloadUrl ? (
            <a
              className="text-[0.95rem] text-accent underline decoration-accent/40 underline-offset-[3px] hover:decoration-accent"
              href={downloadUrl}
              target="_blank"
              rel="noreferrer"
            >
              {t("download")}
            </a>
          ) : null}
        </div>
        {foreign ? (
          <p className="text-[0.95rem] text-muted-foreground">
            <SupportLine support={support} />
          </p>
        ) : null}
      </Panel>
    </section>
  );
}
