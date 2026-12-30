"use client";

import { Badge } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useId } from "react";
import { careersKeys, getSentForms, type SentForm } from "./admin-api";

/** What someone sent with the careers page's form (ADR-0151): their answers, and that they
 * applied again. Nothing for an application that came another way. */
export function SentForms({ applicationId }: { applicationId: string }) {
  const t = useTranslations("candidates.sentForms");
  const id = useId();
  const forms = useQuery({
    queryKey: careersKeys.sentForms(applicationId),
    queryFn: () => getSentForms(applicationId),
  });
  if (!forms.data?.length) return null;
  return (
    <section aria-labelledby={id} className="grid gap-2.5">
      <h3 id={id} className="font-semibold text-[0.9375rem]">
        {t("title")}
      </h3>
      {forms.data.map((form) => (
        <OneForm key={form.id} form={form} />
      ))}
    </section>
  );
}

function OneForm({ form }: { form: SentForm }) {
  const t = useTranslations("candidates.sentForms");
  const format = useFormatter();
  const said = (kind: string, answer: string | null) =>
    answer === null ? null : kind === "yes_no" ? t(answer === "yes" ? "yes" : "no") : answer;
  const rows: [string, string, string | null][] = [
    ["name", t("name"), form.name],
    ["email", t("email"), form.email],
    ...(form.phone ? [["phone", t("phone"), form.phone] as [string, string, string]] : []),
    ...(form.filename ? [["file", t("file"), form.filename] as [string, string, string]] : []),
    ...form.answers.map(
      (answer) =>
        [`answer-${answer.id}`, answer.label, said(answer.kind, answer.answer)] as [
          string,
          string,
          string | null,
        ],
    ),
  ];
  return (
    <div className="surface-card grid gap-3 p-4">
      <p className="flex flex-wrap items-center gap-2 text-muted-foreground text-sm">
        {t("sent", {
          date: format.dateTime(new Date(form.sent_at), {
            dateStyle: "medium",
            timeStyle: "short",
          }),
        })}
        {form.repeated ? <Badge tone="info">{t("again")}</Badge> : null}
        {form.future_jobs ? <Badge tone="neutral">{t("future")}</Badge> : null}
      </p>
      <dl className="grid gap-3 text-sm">
        {rows.map(([key, term, value]) => (
          <div key={key} className="grid gap-0.5">
            <dt className="text-muted-foreground text-xs">{term}</dt>
            <dd
              className={
                value === null ? "text-muted-foreground" : "whitespace-pre-line break-words"
              }
            >
              {value ?? t("noAnswer")}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
