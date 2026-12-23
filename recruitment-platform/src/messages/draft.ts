"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  type EmailText,
  listTemplates,
  messageKeys,
  PURPOSES,
  type Purpose,
  type TemplateList,
} from "./api";

export type When = "now" | "tomorrow" | "chosen";

/** An email being written. `choice` is the text it began with: one of the organisation's, or the
 * product's own for a purpose. */
export interface Draft {
  purpose: Purpose;
  choice: string;
  templateId: string | null;
  subject: string;
  body: string;
  when: When;
  /** A `datetime-local` value, for "chosen". */
  at: string;
}

export interface Choice {
  value: string;
  purpose: Purpose;
  name: string;
  own: boolean;
  templateId: string | null;
  subject: string;
  body: string;
}

/** The texts to begin with, the organisation's own first, for these purposes. */
export function choicesOf(list: TemplateList, purposes: readonly Purpose[]): Choice[] {
  return purposes.flatMap((purpose) => [
    ...list.items
      .filter((item) => item.purpose === purpose)
      .map((item) => ({
        value: item.id,
        purpose,
        name: item.name,
        own: true,
        templateId: item.id,
        subject: item.subject,
        body: item.body,
      })),
    ...list.defaults
      .filter((item) => item.purpose === purpose)
      .map((item) => ({
        value: `default-${purpose}`,
        purpose,
        name: item.name,
        own: false,
        templateId: null,
        subject: item.subject,
        body: item.body,
      })),
  ]);
}

export function begin(choice: Choice, kept?: Pick<Draft, "when" | "at">): Draft {
  return {
    purpose: choice.purpose,
    choice: choice.value,
    templateId: choice.templateId,
    subject: choice.subject,
    body: choice.body,
    when: kept?.when ?? "now",
    at: kept?.at ?? "",
  };
}

/** Whether a message that begins blank still says nothing but the greeting and the name. */
export function unwritten(draft: Draft, choices: readonly Choice[]): boolean {
  if (draft.choice !== "default-general") return false;
  const words = (text: string) => text.replace(/\s+/g, " ").trim();
  const blank = choices.find((choice) => choice.value === draft.choice);
  return blank !== undefined && words(draft.body) === words(blank.body);
}

/** Tomorrow at 10 in the morning, in the reader's time zone. */
export function tomorrowMorning(now = new Date()): Date {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 10, 0, 0, 0);
}

export function sendAt(draft: Pick<Draft, "when" | "at">, now = new Date()): string | null {
  if (draft.when === "now") return null;
  if (draft.when === "tomorrow") return tomorrowMorning(now).toISOString();
  const at = new Date(draft.at);
  return Number.isNaN(at.getTime()) ? null : at.toISOString();
}

/** Whether the time chosen is one the email can wait for. */
export function timeMissing(draft: Draft, now = new Date()): boolean {
  if (draft.when !== "chosen") return false;
  const at = sendAt(draft, now);
  return at === null || new Date(at) <= now;
}

export function emailText(draft: Draft): EmailText {
  return {
    subject: draft.subject.trim(),
    body: draft.body.trim(),
    template_id: draft.templateId,
    send_at: sendAt(draft),
  };
}

/** The email being written for `purpose` (any text when none), once the texts have loaded. */
export function useDraft(purpose?: Purpose) {
  const templates = useQuery({ queryKey: messageKeys.templates, queryFn: listTemplates });
  const choices = templates.data ? choicesOf(templates.data, purpose ? [purpose] : PURPOSES) : [];
  const [draft, setDraft] = useState<Draft | null>(null);
  const first = choices[0];
  useEffect(() => {
    if (!draft && first) setDraft(begin(first));
  }, [draft, first]);
  return { draft, setDraft, choices, fields: templates.data?.fields ?? [], templates };
}

/** `value`, once it has stopped changing for a moment. */
export function useSettled<T>(value: T, ms = 350): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return settled;
}
