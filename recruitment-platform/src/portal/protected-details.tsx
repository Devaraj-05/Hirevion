"use client";

import { Button, Checkbox, Label } from "@hirevion/ui";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { deleteProtectedDetails, type ProtectedDetails, saveProtectedDetails } from "./api";

type Key = ProtectedDetails["questions"][number]["question"];
type Problem = "agree" | "changed" | "limited" | "unavailable";

/**
 * Details the law protects, which a candidate may give so that the company can check its hiring is
 * fair (audit Q95; ADR-0143). Apart from everything else in the portal: nothing is chosen for
 * them, every question can stay empty or be declined, and all of it can be deleted here.
 */
export function ProtectedDetailsForm({ details: first }: { details: ProtectedDetails }) {
  const t = useTranslations("portal.protectedDetails");
  const format = useFormatter();
  const id = useId();
  const [details, setDetails] = useState(first);
  const [answers, setAnswers] = useState<Record<string, string>>(first.answers);
  const [agreed, setAgreed] = useState(false);
  const [working, setWorking] = useState(false);
  const [told, setTold] = useState<"saved" | "deleted" | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const kept = details.answered_on !== null;
  const given = Object.keys(answers).length > 0;
  const day = (value: string) =>
    format.dateTime(new Date(`${value}T12:00:00Z`), { dateStyle: "long", timeZone: "UTC" });

  async function save(event: FormEvent) {
    event.preventDefault();
    setTold(null);
    if (!agreed) {
      setProblem("agree");
      return;
    }
    setProblem(null);
    setWorking(true);
    const result = await saveProtectedDetails(
      Object.fromEntries(
        details.questions.map(({ question }) => [question, answers[question] ?? null]),
      ),
      details.notice_version,
    );
    setWorking(false);
    if (!result.ok) {
      setProblem(result.reason);
      return;
    }
    setDetails(result.details);
    setAnswers(result.details.answers);
    setAgreed(false);
    setTold("saved");
  }

  async function remove() {
    setTold(null);
    setProblem(null);
    setWorking(true);
    const result = await deleteProtectedDetails();
    setWorking(false);
    if (result !== "ok") {
      setProblem(result);
      return;
    }
    setDetails({ ...details, answers: {}, answered_on: null, keep_until: null });
    setAnswers({});
    setAgreed(false);
    setTold("deleted");
  }

  function choose(question: Key, answer: string | null) {
    setTold(null);
    setAnswers((now) => {
      const { [question]: _, ...rest } = now;
      return answer === null ? rest : { ...rest, [question]: answer };
    });
  }

  return (
    <div className="grid gap-6 text-sm">
      <ul className="grid max-w-prose list-disc gap-1.5 pl-5">
        {details.notice.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <p role="status" className="font-medium empty:hidden">
        {told ? t(`told.${told}`) : null}
      </p>
      {kept && details.answered_on && details.keep_until ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface-muted p-4">
          <p>{t("kept", { date: day(details.answered_on), until: day(details.keep_until) })}</p>
          <Button variant="secondary" disabled={working} onClick={() => void remove()}>
            {t("delete")}
          </Button>
        </div>
      ) : null}
      {details.questions.length > 0 ? (
        <form
          method="post"
          noValidate
          autoComplete="off"
          onSubmit={(event) => void save(event)}
          className="surface-card grid gap-6 bg-surface p-5"
        >
          {details.questions.map(({ question, options }) => (
            <fieldset key={question} className="grid gap-2">
              <legend className="mb-2 font-semibold">{t(`questions.${question}`)}</legend>
              {[...options, details.declined].map((option) => (
                <label key={option} className="flex min-h-6 w-fit items-center gap-2">
                  <input
                    type="radio"
                    name={`${id}-${question}`}
                    value={option}
                    checked={answers[question] === option}
                    onChange={() => choose(question, option)}
                    className="size-4 accent-[var(--accent)]"
                  />
                  {option === details.declined
                    ? t("declined")
                    : t(`answers.${question}.${option}` as "answers.sex.female")}
                </label>
              ))}
              {answers[question] ? (
                <button
                  type="button"
                  className="w-fit text-muted-foreground text-xs underline"
                  onClick={() => choose(question, null)}
                >
                  {t("clear")}
                </button>
              ) : null}
            </fieldset>
          ))}
          <div className="flex items-start gap-2 border-border border-t pt-4">
            <Checkbox
              id={`${id}-agree`}
              checked={agreed}
              aria-invalid={problem === "agree" ? true : undefined}
              onCheckedChange={(checked) => setAgreed(checked === true)}
            />
            <Label htmlFor={`${id}-agree`} className="max-w-prose font-normal leading-snug">
              {t("agree", { days: details.keep_days })}
            </Label>
          </div>
          {problem ? (
            <p role="alert" className="text-danger">
              {t(`problems.${problem}`)}
            </p>
          ) : null}
          <div>
            <Button type="submit" disabled={working || (!given && !kept)}>
              {t("save")}
            </Button>
          </div>
        </form>
      ) : (
        <p>{t("stopped")}</p>
      )}
    </div>
  );
}
