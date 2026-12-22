import { useTranslations } from "use-intl";
import type { SupportContact } from "../../checks/app-list";
import { SupportLine } from "../../ui/help";
import { Button, Spinner } from "../../ui/kit";
import { type ErrorKey, errorKey } from "../errors";

/** The voice connection is gone, and what the app is doing about it. */
export interface Lost {
  error: ErrorKey;
  /** A new connection is being made now. */
  retrying: boolean;
  /** The app tries again by itself; when it has stopped, "Try again" is the candidate's. */
  willRetry: boolean;
}

export function lostBecause(failure: unknown, willRetry: boolean): Lost {
  return { error: errorKey(failure), retrying: false, willRetry };
}

/**
 * No voice connection, so no interview for the moment (ADR-0104: every answer is spoken). It takes
 * the voices' place and says what happened, what the app is doing, and who can help.
 */
export function VoiceLost({
  lost,
  support,
  onRetry,
}: {
  lost: Lost;
  support: SupportContact | null;
  onRetry: () => void;
}) {
  const t = useTranslations("interview.voiceLost");
  const errors = useTranslations("errors");
  return (
    <section className="voice-lost" role="alert">
      <h2 className="font-semibold text-[1.05rem]">{t("title")}</h2>
      <p>
        {t(lost.retrying || lost.willRetry ? "retrying" : "stopped")}{" "}
        {lost.error === "unknown" ? null : errors(lost.error)}
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-2">
        <Button disabled={lost.retrying} onClick={onRetry}>
          {lost.retrying ? <Spinner /> : null}
          {t(lost.retrying ? "connecting" : "again")}
        </Button>
        <p className="min-w-0 text-[0.9rem] text-muted-foreground">
          <SupportLine support={support} />
        </p>
      </div>
    </section>
  );
}
