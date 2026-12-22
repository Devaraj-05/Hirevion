import { Checkbox, Label } from "@hirevion/ui";
import { useId, useState } from "react";
import { useTranslations } from "use-intl";
import { type Briefing, commands } from "../../native/commands";
import { Notice, TextButton } from "../../ui/kit";
import { AdjustmentForm } from "../adjustment";
import { agreeToTerms } from "../consent";
import { type ErrorKey, errorKey } from "../errors";

/**
 * The first step (C8-43): the rules, what is recorded and how long it is kept, all on the page,
 * before anything looks at the candidate or their computer. Then one Terms and Conditions checkbox
 * (PRD §30, §83; product owner, 2026-11-15): ticking it accepts every item listed. A candidate who
 * can't agree can ask for an adjustment instead.
 */
export function TermsStep({
  interviewId,
  briefing,
  onAgreed,
  onError,
}: {
  interviewId: string;
  briefing: Briefing;
  onAgreed: (consentId: string) => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("consent");
  const errors = useTranslations("errors");
  const id = useId();
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  const [incomplete, setIncomplete] = useState(false);
  const [asking, setAsking] = useState(false);

  async function agree() {
    setWorking(true);
    setError(null);
    setIncomplete(false);
    try {
      const result = await commands.consents(interviewId, agreeToTerms(briefing.notice));
      if (result.complete) onAgreed(result.id);
      else {
        setIncomplete(true);
        setAsking(true);
      }
    } catch (failure) {
      onError(failure);
      setError(errorKey(failure));
    } finally {
      setWorking(false);
    }
  }

  const kept = briefing.kept_days;
  return (
    <div className="grid gap-7">
      {/* The rules, said plainly (owner, 2026-11-21: warn before they agree). No red and no
          shield: most candidates do nothing wrong (C8-43). The interviewer says them again. */}
      <section aria-labelledby={`${id}-rules`} className="grid gap-1.5">
        <h3 id={`${id}-rules`} className="font-semibold">
          {t("rulesTitle")}
        </h3>
        <p className="max-w-[68ch]">{t("rules")}</p>
      </section>

      <section aria-labelledby={`${id}-items`} className="grid gap-3">
        <h3 id={`${id}-items`} className="font-semibold">
          {t("itemsTitle")}
        </h3>
        <dl className="grid border-border border-t">
          {briefing.notice.items.map((item) => (
            <div
              key={item.purpose}
              className="grid gap-x-5 border-border border-b py-2.5 sm:grid-cols-[11rem_minmax(0,1fr)]"
            >
              <dt className="font-medium">
                {t(`purposes.${item.purpose}` as "purposes.camera")}
                {item.required ? null : (
                  <span className="font-normal text-muted-foreground"> {t("optional")}</span>
                )}
              </dt>
              <dd className="text-muted-foreground">{item.text}</dd>
            </div>
          ))}
        </dl>
        {kept ? (
          <p className="max-w-[68ch]">
            {t("kept", { recordings: kept.recordings, report: kept.report })}
          </p>
        ) : null}
      </section>

      <div className="grid gap-4">
        <div className="flex items-start gap-3">
          <Checkbox
            id={`${id}-terms`}
            className="mt-0.5 size-5"
            checked={working}
            disabled={working}
            onCheckedChange={(checked) => {
              if (checked === true) void agree();
            }}
          />
          <Label htmlFor={`${id}-terms`} className="font-medium text-base">
            {t("agree")}
          </Label>
        </div>
        {error ? (
          <Notice role="alert" tone="danger">
            {errors(error)}
          </Notice>
        ) : null}
        {incomplete ? <Notice role="alert">{t("incomplete")}</Notice> : null}
        <TextButton aria-expanded={asking} onClick={() => setAsking((open) => !open)}>
          {t("cantAgree")}
        </TextButton>
        {asking ? (
          <section
            className="fade-in grid gap-4 rounded-[6px] border border-border bg-surface-muted p-5"
            aria-labelledby={`${id}-adjust`}
          >
            <div className="grid gap-1">
              <h3 id={`${id}-adjust`} className="font-semibold">
                {t("adjustTitle")}
              </h3>
              <p className="text-muted-foreground">{t("adjustLead")}</p>
            </div>
            <AdjustmentForm interviewId={interviewId} onError={onError} />
          </section>
        ) : null}
      </div>
    </div>
  );
}
