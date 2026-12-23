import { Checkbox, Dialog, DialogContent, Label, Markdown } from "@hirevion/ui";
import { type ReactNode, useId, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../../checks/app-list";
import { type Briefing, commands } from "../../native/commands";
import { Button, Notice, TextButton } from "../../ui/kit";
import { AdjustmentForm } from "../adjustment";
import { answersTo, partsOf } from "../consent";
import { type ErrorKey, errorKey } from "../errors";

/**
 * The first step (C8-43): the rules, what is collected and how long it is kept, all on the page,
 * before anything looks at the candidate or their computer. Then their consent, purpose by purpose
 * (Q149, ADR-0128): one box for each thing the interview needs, one for each thing that is their
 * own choice, none ticked for them. A no to a choice changes nothing else; a candidate who can't
 * agree to something needed can ask the company for something else instead.
 */
export function TermsStep({
  interviewId,
  briefing,
  support,
  onAgreed,
  onError,
}: {
  interviewId: string;
  briefing: Briefing;
  /** The person to write to when they can't agree. */
  support: SupportContact | null;
  /** The consent's id, and what they said no to: the steps after this one follow it. */
  onAgreed: (consentId: string, refused: string[]) => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("consent");
  const errors = useTranslations("errors");
  const id = useId();
  const { notice } = briefing;
  const { needed, choices } = partsOf(notice);
  const [agreed, setAgreed] = useState<ReadonlySet<string>>(new Set());
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  const [incomplete, setIncomplete] = useState(false);
  const [asking, setAsking] = useState(false);
  const [reading, setReading] = useState<string | null>(null);
  const boxes = useRef(new Map<string, HTMLButtonElement>());

  const missing = needed.filter((part) => !agreed.has(part.key));

  async function submit() {
    setError(null);
    if (missing.length > 0) {
      setIncomplete(true);
      boxes.current.get(missing[0]?.key ?? "")?.focus();
      return;
    }
    setWorking(true);
    setIncomplete(false);
    try {
      const body = answersTo(notice, agreed, chosen);
      const result = await commands.consents(interviewId, body);
      if (result.complete) {
        const refused = choices.filter((choice) => !chosen.has(choice.purpose));
        onAgreed(
          result.id,
          refused.map((choice) => choice.purpose),
        );
      } else setIncomplete(true);
    } catch (failure) {
      onError(failure);
      setError(errorKey(failure));
    } finally {
      setWorking(false);
    }
  }

  const kept = briefing.kept_days;
  const purpose = (key: string) => t(`purposes.${key}` as "purposes.camera");
  const open = notice.policies.find((policy) => policy.key === reading) ?? null;
  return (
    <div className="grid gap-8">
      {/* The rules, said plainly (owner, 2026-11-21: warn before they agree). No red and no
          shield: most candidates do nothing wrong (C8-43). The interviewer says them again. */}
      <section aria-labelledby={`${id}-rules`} className="grid gap-1.5">
        <h3 id={`${id}-rules`} className="font-semibold">
          {t("rulesTitle")}
        </h3>
        <p className="max-w-[68ch]">{t("rules")}</p>
      </section>

      <section aria-labelledby={`${id}-needed`} className="grid gap-4">
        <div className="grid gap-1.5">
          <h3 id={`${id}-needed`} className="font-semibold">
            {t("neededTitle")}
          </h3>
          <p className="max-w-[68ch] text-muted-foreground">{t("neededLead")}</p>
        </div>
        {needed.map((part) => (
          <section
            key={part.key}
            aria-labelledby={`${id}-${part.key}`}
            className="rounded-[6px] border border-border"
          >
            <div className="grid gap-1 px-4 pt-3.5 pb-3">
              <h4 id={`${id}-${part.key}`} className="font-medium">
                {part.title}
              </h4>
              <p className="max-w-[68ch] text-muted-foreground">{part.text}</p>
            </div>
            <dl className="grid border-border border-t">
              {part.items.map((item) => (
                <Row key={item.purpose} name={purpose(item.purpose)}>
                  {item.text}
                </Row>
              ))}
            </dl>
            <div className="flex items-start gap-3 rounded-b-[6px] bg-surface-muted px-4 py-3">
              <Checkbox
                id={`${id}-${part.key}-yes`}
                ref={(element) => {
                  if (element) boxes.current.set(part.key, element);
                }}
                className="mt-0.5 size-5"
                checked={agreed.has(part.key)}
                disabled={working}
                aria-labelledby={`${id}-${part.key}-label ${id}-${part.key}`}
                aria-invalid={incomplete && !agreed.has(part.key)}
                onCheckedChange={(on) => setAgreed((now) => toggled(now, part.key, on === true))}
              />
              <Label
                id={`${id}-${part.key}-label`}
                htmlFor={`${id}-${part.key}-yes`}
                className="font-medium text-base"
              >
                {t("agree")}
              </Label>
            </div>
          </section>
        ))}
      </section>

      {choices.length > 0 ? (
        <section aria-labelledby={`${id}-choices`} className="grid gap-4">
          <div className="grid gap-1.5">
            <h3 id={`${id}-choices`} className="font-semibold">
              {t("choicesTitle")}
            </h3>
            <p className="max-w-[68ch] text-muted-foreground">{t("choicesLead")}</p>
          </div>
          <div className="grid rounded-[6px] border border-border">
            {choices.map((item) => (
              <div
                key={item.purpose}
                className="flex items-start gap-3 border-border border-b px-4 py-3 last:border-b-0"
              >
                <Checkbox
                  id={`${id}-${item.purpose}-yes`}
                  className="mt-0.5 size-5"
                  checked={chosen.has(item.purpose)}
                  disabled={working}
                  aria-describedby={`${id}-${item.purpose}-text`}
                  onCheckedChange={(on) =>
                    setChosen((now) => toggled(now, item.purpose, on === true))
                  }
                />
                <div className="grid gap-0.5">
                  <Label htmlFor={`${id}-${item.purpose}-yes`} className="font-medium text-base">
                    {t(`allow.${item.purpose}` as "allow.audio")}
                  </Label>
                  <p
                    id={`${id}-${item.purpose}-text`}
                    className="max-w-[62ch] text-muted-foreground"
                  >
                    {item.text}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <section aria-labelledby={`${id}-rights`} className="grid gap-2">
        <h3 id={`${id}-rights`} className="font-semibold">
          {t("rightsTitle")}
        </h3>
        <ul className="grid max-w-[68ch] list-disc gap-1 pl-5">
          {kept ? <li>{t("kept", { recordings: kept.recordings, report: kept.report })}</li> : null}
          {notice.rights.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        {notice.policies.length > 0 ? (
          <p className="flex flex-wrap gap-x-5 gap-y-1 pt-1">
            {notice.policies.map((policy) => (
              <TextButton key={policy.key} onClick={() => setReading(policy.key)}>
                {policy.title}
              </TextButton>
            ))}
          </p>
        ) : null}
      </section>

      <div className="grid gap-4">
        {error ? (
          <Notice role="alert" tone="danger">
            {errors(error)}
          </Notice>
        ) : null}
        {incomplete ? <Notice role="alert">{t("incomplete")}</Notice> : null}
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
          <Button size="lg" disabled={working} onClick={() => void submit()}>
            {t("continue")}
          </Button>
          <TextButton aria-expanded={asking} onClick={() => setAsking((now) => !now)}>
            {t("cantAgree")}
          </TextButton>
        </div>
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
              {support?.email ? (
                <p className="text-muted-foreground">
                  {t("adjustContact", { email: support.email })}
                </p>
              ) : null}
            </div>
            <AdjustmentForm interviewId={interviewId} onError={onError} />
          </section>
        ) : null}
      </div>

      <Dialog open={open !== null} onOpenChange={(now) => (now ? undefined : setReading(null))}>
        {open ? (
          <DialogContent
            title={open.title}
            closeLabel={t("closePolicy")}
            className="max-h-[80vh] w-[min(46rem,92vw)] max-w-none overflow-y-auto"
          >
            <Markdown source={open.body} idPrefix={open.key} onPolicy={setReading} />
          </DialogContent>
        ) : null}
      </Dialog>
    </div>
  );
}

function Row({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="grid gap-x-5 border-border border-b px-4 py-2.5 last:border-b-0 sm:grid-cols-[11rem_minmax(0,1fr)]">
      <dt className="font-medium">{name}</dt>
      <dd className="text-muted-foreground">{children}</dd>
    </div>
  );
}

function toggled(set: ReadonlySet<string>, key: string, on: boolean): ReadonlySet<string> {
  const next = new Set(set);
  if (on) next.add(key);
  else next.delete(key);
  return next;
}
