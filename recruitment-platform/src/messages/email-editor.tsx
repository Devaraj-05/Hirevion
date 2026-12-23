"use client";

import { Button, Input, Label, NativeSelect, Skeleton, Textarea } from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState } from "react";
import { isoToLocal } from "@/interviews/assigned-api";
import { useTimeZoneName } from "@/ui/use-time-zone-name";
import {
  BODY_MAX,
  type MessagePreview,
  messageKeys,
  previewMessage,
  type SkipCode,
  SUBJECT_MAX,
} from "./api";
import {
  begin,
  type Choice,
  type Draft,
  timeMissing,
  tomorrowMorning,
  useSettled,
  type When,
} from "./draft";
import { useMessageProblem } from "./problems";

const FIELD = /\{\{\s*([^{}]*?)\s*\}\}/g;
const HOUR_MS = 3_600_000;
const WHENS = ["now", "tomorrow", "chosen"] as const satisfies readonly When[];

/** The fields a text names that don't exist: they'd be refused, so they're pointed out. */
export function unknownFields(text: string, fields: readonly string[]): string[] {
  const found = [...text.matchAll(FIELD)].map((match) => match[1] ?? "");
  return [...new Set(found.filter((name) => !fields.includes(name)))];
}

/**
 * The email as it's written: the text to begin with, its subject and words with the fields that
 * can be put in, and when it goes out. `choices` with one entry shows no menu.
 */
export function EmailFields({
  draft,
  choices,
  fields,
  onChange,
}: {
  draft: Draft;
  choices: readonly Choice[];
  fields: readonly string[];
  onChange: (next: Draft) => void;
}) {
  const t = useTranslations("emails.editor");
  const names = useTranslations("emails.fields");
  const format = useFormatter();
  const zone = useTimeZoneName();
  const id = useId();
  const body = useRef<HTMLTextAreaElement>(null);
  const unknown = unknownFields(`${draft.subject}\n${draft.body}`, fields);
  const late = timeMissing(draft);

  /** Puts a field where the cursor is in the text. */
  function insert(name: string) {
    const area = body.current;
    const piece = `{{${name}}}`;
    const from = area?.selectionStart ?? draft.body.length;
    const to = area?.selectionEnd ?? from;
    onChange({ ...draft, body: draft.body.slice(0, from) + piece + draft.body.slice(to) });
    requestAnimationFrame(() => {
      area?.focus();
      area?.setSelectionRange(from + piece.length, from + piece.length);
    });
  }

  return (
    <div className="grid gap-4">
      {choices.length > 1 ? (
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-choice`}>{t("begin")}</Label>
          <NativeSelect
            id={`${id}-choice`}
            value={draft.choice}
            onChange={(event) => {
              const next = choices.find((one) => one.value === event.target.value);
              if (next) onChange(begin(next, draft));
            }}
            options={choices.map((one) => ({
              value: one.value,
              label: one.own ? one.name : t("standard", { name: t(`defaults.${one.purpose}`) }),
            }))}
          />
        </div>
      ) : null}
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-subject`}>{t("subject")}</Label>
        <Input
          id={`${id}-subject`}
          value={draft.subject}
          maxLength={SUBJECT_MAX}
          onChange={(event) => onChange({ ...draft, subject: event.target.value })}
        />
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-body`}>{t("text")}</Label>
        <Textarea
          ref={body}
          id={`${id}-body`}
          rows={10}
          value={draft.body}
          maxLength={BODY_MAX}
          aria-invalid={unknown.length > 0 ? true : undefined}
          aria-describedby={unknown.length > 0 ? `${id}-unknown` : `${id}-insert`}
          onChange={(event) => onChange({ ...draft, body: event.target.value })}
        />
        {unknown.length > 0 ? (
          <p id={`${id}-unknown`} role="alert" className="text-danger text-xs">
            {t("unknown", {
              count: unknown.length,
              names: unknown.map((n) => `{{${n}}}`).join(", "),
            })}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-1.5">
          <span id={`${id}-insert`} className="text-muted-foreground text-xs">
            {t("insert")}
          </span>
          {fields.map((name) => (
            <Button
              key={name}
              type="button"
              size="sm"
              variant="secondary"
              className="h-7 px-2 font-normal text-xs"
              onClick={() => insert(name)}
            >
              {names.has(name as "name") ? names(name as "name") : name}
            </Button>
          ))}
        </div>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-when`}>{t("when")}</Label>
          <NativeSelect
            id={`${id}-when`}
            value={draft.when}
            onChange={(event) => {
              const when = event.target.value as When;
              onChange({
                ...draft,
                when,
                at:
                  when === "chosen" && !draft.at
                    ? isoToLocal(new Date(Date.now() + HOUR_MS))
                    : draft.at,
              });
            }}
            options={WHENS.map((when) => ({
              value: when,
              label:
                when === "tomorrow"
                  ? t("whens.tomorrow", {
                      time: format.dateTime(tomorrowMorning(), {
                        weekday: "short",
                        day: "numeric",
                        month: "short",
                        hour: "numeric",
                        minute: "2-digit",
                      }),
                    })
                  : t(`whens.${when}`),
            }))}
          />
        </div>
        {draft.when === "chosen" ? (
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-at`}>{t("at")}</Label>
            <Input
              id={`${id}-at`}
              type="datetime-local"
              value={draft.at}
              aria-invalid={late ? true : undefined}
              aria-describedby={late ? `${id}-late` : `${id}-zone`}
              onChange={(event) => onChange({ ...draft, at: event.target.value })}
            />
            {late ? (
              <p id={`${id}-late`} className="text-danger text-xs">
                {t("late")}
              </p>
            ) : (
              <p id={`${id}-zone`} className="text-muted-foreground text-xs">
                {t("zone", { zone: zone(draft.at) })}
              </p>
            )}
          </div>
        ) : null}
        {draft.when === "now" ? null : (
          <p className="text-muted-foreground text-xs sm:col-span-2">
            {draft.purpose === "general" ? t("cancelHint") : t("cancelHintDecision")}
          </p>
        )}
      </div>
    </div>
  );
}

/** What each person would get, from the server, and who gets nothing with why. It follows the
 * text a moment after it stops changing. */
export function usePreview({
  draft,
  applicationIds,
  show,
  deciding = false,
  again = false,
  fields,
}: {
  draft: Draft | null;
  applicationIds: readonly string[];
  show: string | null;
  deciding?: boolean;
  again?: boolean;
  fields: readonly string[];
}) {
  const subject = useSettled(draft?.subject.trim() ?? "");
  const body = useSettled(draft?.body.trim() ?? "");
  const ready =
    draft !== null &&
    subject !== "" &&
    body !== "" &&
    unknownFields(`${subject}\n${body}`, fields).length === 0;
  const ids = [...applicationIds];
  return useQuery({
    queryKey: [
      ...messageKeys.preview,
      { ids, purpose: draft?.purpose, templateId: draft?.templateId, subject, body, show },
      { deciding, again },
    ],
    queryFn: () =>
      previewMessage({
        application_ids: ids,
        purpose: draft?.purpose ?? "general",
        template_id: draft?.templateId ?? null,
        subject,
        body,
        show,
        deciding,
        again,
      }),
    enabled: ready && ids.length > 0,
    placeholderData: keepPreviousData,
    // Somebody may have decided, or an address failed, meanwhile: never an old answer.
    gcTime: 0,
  });
}

type Preview = ReturnType<typeof usePreview>;

/** The email as one of them will read it. */
export function PreviewCard({
  preview,
  show,
  onShow,
}: {
  preview: Preview;
  show: string | null;
  onShow: (applicationId: string) => void;
}) {
  const t = useTranslations("emails.preview");
  const problems = useMessageProblem();
  const id = useId();
  const data = preview.data;
  const people = data?.recipients.filter((person) => !person.skip) ?? [];
  const shown = show ?? people[0]?.application_id ?? "";
  return (
    <section aria-label={t("title")} className="grid content-start gap-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Label htmlFor={people.length > 1 ? `${id}-who` : undefined}>{t("title")}</Label>
        {people.length > 1 ? (
          <NativeSelect
            id={`${id}-who`}
            className="w-48"
            value={shown}
            onChange={(event) => onShow(event.target.value)}
            options={people.map((person) => ({ value: person.application_id, label: person.name }))}
          />
        ) : null}
      </div>
      {preview.isError ? (
        <p role="alert" className="text-danger text-sm">
          {problems.message(preview.error) ?? t("failed")}
        </p>
      ) : data ? (
        <div className="grid gap-2 rounded-xl bg-surface-muted p-4 text-sm">
          <p className="text-muted-foreground text-xs">{t("to", { address: data.to ?? "—" })}</p>
          <p className="break-words font-medium">{data.subject}</p>
          <p className="max-h-80 overflow-y-auto whitespace-pre-wrap break-words">{data.text}</p>
          <p className="border-border border-t pt-2 text-muted-foreground text-xs">
            {t("private")}
          </p>
        </div>
      ) : (
        <Skeleton className="h-48 w-full" />
      )}
    </section>
  );
}

/** Those who won't get the email, each with why; nothing when everybody will. */
export function LeftOut({ people }: { people: MessagePreview["recipients"] }) {
  const t = useTranslations("emails.leftOut");
  const format = useFormatter();
  const out = people.filter((person) => person.skip);
  if (out.length === 0) return null;
  const why = (code: SkipCode, before: string | null) =>
    code === "already_sent" && before
      ? t("alreadySentOn", { date: format.dateTime(new Date(before), { dateStyle: "medium" }) })
      : t(`why.${code}`);
  return (
    <div className="grid gap-1.5 text-sm">
      <p>{t("title", { count: out.length })}</p>
      <ul
        aria-label={t("label")}
        className="max-h-32 list-disc overflow-y-auto rounded-xl bg-warning-subtle py-3 pr-4 pl-8"
      >
        {out.map((person) => (
          <li key={person.application_id}>
            {t("person", {
              name: person.name,
              why: why(person.skip as SkipCode, person.sent_before),
            })}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Keeps the person shown among those chosen. */
export function useShown(ids: readonly string[]) {
  const [show, setShow] = useState<string | null>(null);
  const gone = show !== null && !ids.includes(show);
  useEffect(() => {
    if (gone) setShow(null);
  }, [gone]);
  return [gone ? null : show, setShow] as const;
}
