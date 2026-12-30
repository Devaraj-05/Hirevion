"use client";

import { Button, Input, Label, NativeSelect, Textarea } from "@hirevion/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { type ApplyForm, type Problem, renewForm, sendApplication } from "./apply";
import { pause, solve } from "./work";

const MAX_BYTES = 10 * 1024 * 1024;
const ACCEPT = ".pdf,.docx,.jpg,.jpeg,.png";
/** The API takes no form sent within three seconds of being given out: a program does that. */
const LEAST_MS = 3_500;
const TICK = "mt-0.5 size-4 shrink-0 accent-[var(--color-accent)]";

/** One form's ticket, when it was given out, and the sum worked out for it. */
interface Working {
  form: ApplyForm;
  since: number;
  solution: Promise<string> | null;
}

/**
 * The application form (ADR-0151). It is a plain form that a browser can post by itself; with
 * the page's script, problems show beside their fields without losing what was filled in, and a
 * small sum is worked out unseen from the moment someone starts on the form.
 */
export function ApplicationForm({
  slug,
  jobId,
  company,
  form,
  problem: initial = null,
}: {
  slug: string;
  jobId: string;
  company: string;
  form: ApplyForm;
  /** What was wrong with the form a browser posted by itself. */
  problem?: Problem | null;
}) {
  const t = useTranslations("careers.form");
  const problems = useTranslations("careers.problems");
  const policies = useTranslations("careers.policies");
  const locale = useLocale();
  const router = useRouter();
  const element = useRef<HTMLFormElement>(null);
  const working = useRef<Working>({ form, since: 0, solution: null });
  const stop = useRef<AbortController | null>(null);
  const [problem, setProblem] = useState<Problem | null>(initial);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    working.current.since = Date.now();
    return () => stop.current?.abort();
  }, []);

  // The field to change gets the focus, so a screen reader reads its problem.
  useEffect(() => {
    if (!problem) return;
    const wrong = element.current?.querySelector<HTMLElement>("[aria-invalid=true]");
    (wrong ?? element.current?.querySelector<HTMLElement>("[role=alert]"))?.focus();
  }, [problem]);

  function work(): Promise<string> {
    const current = working.current;
    if (!current.solution) {
      stop.current ??= new AbortController();
      const { ticket, work_bits } = current.form;
      current.solution = solve(ticket, work_bits, stop.current.signal).catch(() => "");
    }
    return current.solution;
  }

  async function sendOnce(data: FormData): Promise<Problem | null> {
    const solution = await work();
    const { form: asked, since } = working.current;
    await pause(Math.max(0, LEAST_MS - (Date.now() - since)));
    data.set("ticket", asked.ticket);
    data.set("solution", solution);
    return sendApplication(slug, jobId, data);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const data = new FormData(event.currentTarget);
    const resume = data.get("resume");
    if (resume instanceof File && resume.size > MAX_BYTES) {
      setProblem({ code: "resume-too-large", field: "resume" });
      return;
    }
    setSending(true);
    setProblem(null);
    let refused = await sendOnce(data);
    if (refused?.code === "form-stale") {
      // The page was open for a day, or this is a correction of a form already sent.
      const renewed = await renewForm(slug, jobId, locale);
      if (renewed) {
        working.current = { form: renewed, since: Date.now(), solution: null };
        refused = await sendOnce(data);
      }
    }
    if (refused) {
      setProblem(refused);
      setSending(false);
    } else {
      router.push(`/careers/${slug}/jobs/${jobId}/sent`);
    }
  }

  const problemAt = (field: string) =>
    problem && problem.field === field ? problems(problem.code) : null;
  const fields = [
    "name",
    "email",
    "phone",
    "resume",
    ...form.questions.map((question) => `answers/${question.id}`),
    ...form.consents.map((consent) => `agree/${consent.purpose}`),
  ];
  const elsewhere = problem && !(problem.field && fields.includes(problem.field));

  return (
    <form
      ref={element}
      method="post"
      action={`/api/v1/careers/${slug}/jobs/${jobId}/applications`}
      encType="multipart/form-data"
      onSubmit={submit}
      onFocus={() => void work()}
      aria-labelledby="apply-title"
      className="grid gap-5"
    >
      <input type="hidden" name="ticket" defaultValue={form.ticket} />
      <input type="hidden" name="locale" defaultValue={locale} />
      {/* A field only a program fills in: out of sight, out of the tab order and unread. */}
      <div aria-hidden="true" className="absolute -left-[9999px] h-px w-px overflow-hidden">
        <label>
          {t("trap")}
          <input type="text" name="home_page" tabIndex={-1} autoComplete="off" />
        </label>
      </div>
      {elsewhere ? (
        <p
          role="alert"
          tabIndex={-1}
          className="rounded-md bg-danger-subtle p-3 text-danger text-sm"
        >
          {problems(problem.code)}
        </p>
      ) : null}
      {initial && problem === initial ? (
        <p className="text-muted-foreground text-sm">{t("back")}</p>
      ) : null}
      <Field id="name" label={t("name")} error={problemAt("name")}>
        {(props) => <Input {...props} name="name" autoComplete="name" required maxLength={200} />}
      </Field>
      <Field id="email" label={t("email")} hint={t("emailHint")} error={problemAt("email")}>
        {(props) => (
          <Input
            {...props}
            name="email"
            type="email"
            autoComplete="email"
            required
            maxLength={254}
          />
        )}
      </Field>
      <Field
        id="phone"
        label={t("phone")}
        note={t("optional")}
        hint={t("phoneHint")}
        error={problemAt("phone")}
      >
        {(props) => <Input {...props} name="phone" type="tel" autoComplete="tel" maxLength={40} />}
      </Field>
      <Field id="resume" label={t("resume")} hint={t("resumeHint")} error={problemAt("resume")}>
        {(props) => (
          <input
            {...props}
            name="resume"
            type="file"
            accept={ACCEPT}
            required
            className="w-full text-sm file:mr-3 file:h-9 file:rounded-md file:border file:border-border file:border-solid file:bg-surface file:px-3 file:font-medium file:text-foreground"
          />
        )}
      </Field>
      {form.questions.length > 0 ? (
        <fieldset className="grid gap-5 border-border border-t pt-5">
          <legend className="float-left w-full font-semibold">{t("questions", { company })}</legend>
          {form.questions.map((question) => {
            const name = `answer_${question.id}`;
            const error = problemAt(`answers/${question.id}`);
            const note = question.required ? undefined : t("optional");
            const options =
              question.kind === "yes_no"
                ? [
                    { value: "yes", label: t("yes") },
                    { value: "no", label: t("no") },
                  ]
                : (question.options ?? []).map((option) => ({ value: option, label: option }));
            return (
              <Field key={question.id} id={name} label={question.label} note={note} error={error}>
                {(props) =>
                  question.kind === "text" ? (
                    <Textarea
                      {...props}
                      name={name}
                      required={question.required}
                      maxLength={2000}
                      rows={3}
                    />
                  ) : question.kind === "number" ? (
                    <Input
                      {...props}
                      name={name}
                      inputMode="decimal"
                      required={question.required}
                      maxLength={30}
                      className="max-w-48"
                    />
                  ) : (
                    <NativeSelect
                      {...props}
                      name={name}
                      required={question.required}
                      defaultValue=""
                      options={[{ value: "", label: t("choose") }, ...options]}
                    />
                  )
                }
              </Field>
            );
          })}
        </fieldset>
      ) : null}
      <fieldset className="grid gap-4 border-border border-t pt-5">
        <legend className="float-left w-full font-semibold">{t("consent")}</legend>
        {form.consents.map((consent) => {
          const id = `agree-${consent.purpose}`;
          const error = problemAt(`agree/${consent.purpose}`);
          return (
            <div key={consent.purpose} className="flex items-start gap-3">
              <input
                id={id}
                type="checkbox"
                name="agree"
                value={consent.purpose}
                required={consent.required}
                aria-invalid={error ? true : undefined}
                aria-describedby={`${id}-note`}
                className={TICK}
              />
              <div className="grid gap-1 text-sm">
                <label htmlFor={id}>
                  {consent.text}
                  {consent.required ? null : (
                    <span className="text-muted-foreground">{` (${t("optional")})`}</span>
                  )}
                </label>
                <div id={`${id}-note`} className="grid gap-1">
                  {error ? <span className="text-danger text-xs">{error}</span> : null}
                  <span className="flex flex-wrap gap-x-3 text-muted-foreground">
                    {t("read")}
                    {consent.policies.map((policy) => (
                      <Link
                        key={policy}
                        href={`/notices/${policy}`}
                        target="_blank"
                        className="inline-flex min-h-6 items-center text-primary underline"
                      >
                        {policies.has(policy as "privacy") ? policies(policy as "privacy") : policy}
                      </Link>
                    ))}
                  </span>
                </div>
              </div>
            </div>
          );
        })}
      </fieldset>
      <div>
        <Button
          type="submit"
          aria-disabled={sending}
          className={sending ? "opacity-60" : undefined}
        >
          {sending ? t("sending") : t("send")}
        </Button>
      </div>
    </form>
  );
}

interface FieldProps {
  id: string;
  "aria-invalid": true | undefined;
  "aria-describedby": string | undefined;
}

function Field({
  id,
  label,
  note,
  hint,
  error,
  children,
}: {
  id: string;
  label: string;
  note?: string | undefined;
  hint?: string;
  error: string | null;
  children: (props: FieldProps) => ReactNode;
}) {
  const said = error ?? hint;
  return (
    <div className="grid max-w-lg gap-1.5">
      <Label htmlFor={id}>
        {label}
        {note ? <span className="font-normal text-muted-foreground">{` (${note})`}</span> : null}
      </Label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": said ? `${id}-note` : undefined,
      })}
      {said ? (
        <p
          id={`${id}-note`}
          className={error ? "text-danger text-xs" : "text-muted-foreground text-xs"}
        >
          {said}
        </p>
      ) : null}
    </div>
  );
}
