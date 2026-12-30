"use client";

import {
  Badge,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  IconButton,
} from "@hirevion/ui";
import { ChevronDown, ChevronUp, Ellipsis, TriangleAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import type { CodingLanguage, QuestionType } from "@/questions/api";
import { levelOf, type PlannedQuestion } from "./plan-api";

export interface QuestionActions {
  disabled: boolean;
  first: boolean;
  last: boolean;
  library: boolean;
  onEdit: () => void;
  onReplace: () => void;
  onLibrary: () => void;
  onRemove: () => void;
  onMove: (by: -1 | 1) => void;
}

/** One planned question: its words, its level and kind, why it's in the interview, what to look
 * at again, and (opened) what a strong answer covers and what may be asked next. */
export function QuestionItem({
  question,
  actions,
  tests,
  replacing = false,
}: {
  question: PlannedQuestion;
  actions?: QuestionActions;
  /** A coding question's tests and accepted approaches. */
  tests?: ReactNode;
  /** Another question is being written in its place. */
  replacing?: boolean;
}) {
  const t = useTranslations("interviews.plan.item");
  const names = useTranslations("questions");
  const level = levelOf(question);
  const type = `types.${question.type as QuestionType}` as const;
  const facts = [
    level ? names(`difficulties.${level}`) : null,
    names.has(type) ? names(type) : null,
    ...question.languages.map((one) => {
      const key = `languages.${one as CodingLanguage}` as const;
      return names.has(key) ? names(key) : one;
    }),
  ].filter(Boolean);
  const reason = `reasons.${question.reason.code}` as const;
  return (
    <li
      aria-busy={replacing || undefined}
      className="grid gap-3 px-5 py-4 sm:grid-cols-[minmax(0,1fr)_auto]"
    >
      <div className="grid min-w-0 gap-2">
        <p className="whitespace-pre-wrap break-words text-[0.9375rem]">{question.text}</p>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground text-xs">
          <span>{facts.join(" · ")}</span>
          {question.added ? <Badge>{t("added")}</Badge> : null}
          {question.edited ? <Badge>{t("edited")}</Badge> : null}
        </p>
        <p className="text-muted-foreground text-xs">
          {replacing
            ? t("writing")
            : t.has(reason)
              ? t(reason, { skill: question.skill })
              : question.reason.message}
        </p>
        {question.warnings.map((warning) => {
          const key = `warnings.${warning.code}` as "warnings.length";
          return (
            <p key={warning.code} className="flex items-start gap-2 text-sm">
              <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
              <span>{t.has(key) ? t(key) : warning.message}</span>
            </p>
          );
        })}
        <Details question={question} />
        {tests}
      </div>
      {actions ? (
        <div className="flex items-start gap-0.5">
          <IconButton
            label={t("up", { text: question.text })}
            icon={<ChevronUp aria-hidden />}
            disabled={actions.disabled || actions.first}
            onClick={() => actions.onMove(-1)}
          />
          <IconButton
            label={t("down", { text: question.text })}
            icon={<ChevronDown aria-hidden />}
            disabled={actions.disabled || actions.last}
            onClick={() => actions.onMove(1)}
          />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <IconButton
                label={t("actions", { text: question.text })}
                icon={<Ellipsis aria-hidden />}
                disabled={actions.disabled}
              />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={actions.onEdit}>{t("edit")}</DropdownMenuItem>
              <DropdownMenuItem onSelect={actions.onReplace}>{t("replace")}</DropdownMenuItem>
              {actions.library ? (
                <DropdownMenuItem onSelect={actions.onLibrary}>
                  {t("replaceLibrary")}
                </DropdownMenuItem>
              ) : null}
              <DropdownMenuItem onSelect={actions.onRemove}>{t("remove")}</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      ) : null}
    </li>
  );
}

function Details({ question }: { question: PlannedQuestion }) {
  const t = useTranslations("interviews.plan.item");
  const { expected_concepts: concepts, follow_ups: followUps, quote } = question;
  if (concepts.length === 0 && followUps.length === 0 && !quote) return null;
  return (
    <details className="text-sm">
      <summary className="inline-flex min-h-6 w-fit cursor-pointer items-center text-accent text-xs hover:underline">
        {t("details")}
      </summary>
      <div className="grid gap-3 pt-2">
        {quote ? (
          <div className="grid gap-0.5">
            <p className="font-medium text-xs">{t("quote")}</p>
            <p className="text-muted-foreground">{`“${quote}”`}</p>
            {question.original ? (
              <p className="text-muted-foreground">
                {t("original")} <q dir="auto">{question.original}</q>
              </p>
            ) : null}
          </div>
        ) : null}
        {concepts.length > 0 ? (
          <div className="grid gap-0.5">
            <p className="font-medium text-xs">{t("concepts")}</p>
            <ul className="grid list-disc gap-0.5 pl-5 text-muted-foreground">
              {concepts.map((concept) => (
                <li key={concept}>{concept}</li>
              ))}
            </ul>
          </div>
        ) : null}
        {followUps.length > 0 ? (
          <div className="grid gap-0.5">
            <p className="font-medium text-xs">{t("followUps")}</p>
            <dl className="grid gap-1 text-muted-foreground">
              {followUps.map((rule) => (
                <div key={rule.when} className="flex flex-wrap gap-x-1.5">
                  <dt>{t(`after.${rule.when}`)}</dt>
                  <dd className="text-foreground">{rule.prompt}</dd>
                </div>
              ))}
            </dl>
          </div>
        ) : null}
      </div>
    </details>
  );
}
