"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Input, Label, NativeSelect, Textarea } from "@hirevion/ui";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import type { JobChoices } from "@/jobs/api";
import { MAX_ROUNDS, ROUND_KINDS, type RoundBody, type RoundItem, type RoundKind } from "./api";

interface Draft {
  /** Its own key on the page: a new round has no id yet. */
  key: string;
  id: string | null;
  name: string;
  kind: RoundKind;
  ownerId: string;
  templateId: string;
  instructions: string;
}

type Start = Pick<RoundItem, "name" | "kind"> &
  Partial<Pick<RoundItem, "id" | "owner_id" | "interview_template_id" | "instructions">>;

let made = 0;
const draft = (from: Start): Draft => ({
  key: from.id ?? `new-${++made}`,
  id: from.id ?? null,
  name: from.name,
  kind: from.kind,
  ownerId: from.owner_id ?? "",
  templateId: from.interview_template_id ?? "",
  instructions: from.instructions ?? "",
});

/** What is wrong with a round before it's sent: no name, or a name used twice. */
function wrong(rounds: readonly Draft[], at: number): "nameNeeded" | "nameTwice" | null {
  const name = (value: string) => value.trim().replace(/\s+/g, " ").toLocaleLowerCase();
  const own = name(rounds[at]?.name ?? "");
  if (!own) return "nameNeeded";
  return rounds.some((other, index) => index < at && name(other.name) === own) ? "nameTwice" : null;
}

/**
 * Arranges a job's rounds: add, rename, reorder with the up and down buttons (they work with the
 * keyboard alone), choose each one's kind, owner and set-up, and put rounds away. Nothing is
 * saved until Save, and then all of it is. `shared` is for the organisation's rounds, which new
 * jobs start from: who runs one and its interview's set-up are each job's own.
 */
export function RoundEditor({
  rounds,
  choices,
  pending,
  error,
  shared = false,
  onSave,
  onCancel,
}: {
  rounds: readonly Start[];
  choices: JobChoices | undefined;
  pending: boolean;
  error: unknown;
  shared?: boolean;
  onSave: (rounds: RoundBody[]) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("jobs.rounds");
  const [drafts, setDrafts] = useState<Draft[]>(() => rounds.map(draft));
  const [checked, setChecked] = useState(false);
  const [said, setSaid] = useState("");
  const list = useRef<HTMLOListElement>(null);
  const focus = useRef<{ key: string; part: string } | null>(null);

  // After a move the button pressed is somewhere else on the page: focus goes with the round.
  useEffect(() => {
    const wanted = focus.current;
    if (!wanted) return;
    focus.current = null;
    const row = list.current?.querySelector(`[data-round="${wanted.key}"]`);
    const at =
      row?.querySelector<HTMLElement>(`[data-part="${wanted.part}"]:not(:disabled)`) ??
      row?.querySelector<HTMLElement>("input");
    at?.focus();
  });

  const change = (key: string, next: Partial<Draft>) =>
    setDrafts((all) => all.map((item) => (item.key === key ? { ...item, ...next } : item)));
  function shift(at: number, by: -1 | 1) {
    const moved = drafts[at];
    const other = drafts[at + by];
    if (!moved || !other) return;
    const next = [...drafts];
    next[at] = other;
    next[at + by] = moved;
    focus.current = { key: moved.key, part: by < 0 ? "up" : "down" };
    setDrafts(next);
    setSaid(t("movedTo", { name: moved.name, position: at + by + 1 }));
  }
  function add() {
    const item = draft({ name: "", kind: "live_interview" });
    focus.current = { key: item.key, part: "name" };
    setDrafts([...drafts, item]);
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    setChecked(true);
    const first = drafts.findIndex((_, index) => wrong(drafts, index));
    if (first >= 0) {
      focus.current = { key: drafts[first]?.key ?? "", part: "name" };
      return;
    }
    onSave(
      drafts.map((item) => ({
        ...(item.id ? { id: item.id } : {}),
        name: item.name.trim(),
        kind: item.kind,
        instructions: item.instructions.trim(),
        owner_id: item.ownerId || null,
        interview_template_id: item.kind === "ai_interview" ? item.templateId || null : null,
      })),
    );
  }

  return (
    <form method="post" noValidate onSubmit={submit} className="grid gap-4">
      <ol ref={list} className="grid gap-3">
        {drafts.map((item, index) => (
          <RoundRow
            key={item.key}
            item={item}
            index={index}
            count={drafts.length}
            choices={choices}
            shared={shared}
            problem={checked ? wrong(drafts, index) : null}
            onChange={(next) => change(item.key, next)}
            onShift={(by) => shift(index, by)}
            onRemove={() => setDrafts(drafts.filter((other) => other.key !== item.key))}
          />
        ))}
      </ol>
      <p className="sr-only" aria-live="polite">
        {said}
      </p>
      <div className="grid gap-1.5">
        <Button
          type="button"
          variant="secondary"
          className="w-fit"
          disabled={drafts.length >= MAX_ROUNDS}
          onClick={add}
        >
          <Plus className="size-4" aria-hidden />
          {t("add")}
        </Button>
        {drafts.length >= MAX_ROUNDS ? (
          <p className="text-muted-foreground text-xs">{t("most", { max: MAX_ROUNDS })}</p>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="rounded-lg bg-danger-subtle p-3 text-danger text-sm">
          {isApiProblem(error) && error.code === "round-in-use"
            ? t("inUse")
            : isApiProblem(error) && error.code === "template-unavailable"
              ? t("templateGone")
              : t("saveFailed")}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t("cancel")}
        </Button>
        <Button type="submit" disabled={pending}>
          {t("save")}
        </Button>
      </div>
    </form>
  );
}

function RoundRow({
  item,
  index,
  count,
  choices,
  shared,
  problem,
  onChange,
  onShift,
  onRemove,
}: {
  item: Draft;
  index: number;
  count: number;
  choices: JobChoices | undefined;
  shared: boolean;
  problem: "nameNeeded" | "nameTwice" | null;
  onChange: (next: Partial<Draft>) => void;
  onShift: (by: -1 | 1) => void;
  onRemove: () => void;
}) {
  const t = useTranslations("jobs.rounds");
  const id = useId();
  const position = index + 1;
  const name = item.name.trim() || t("untitled", { position });
  // Someone who left, or an archived template, is still what the round has: it isn't "no one".
  const offered = (all: readonly { id: string; name: string }[] | undefined, chosen: string) => {
    const found = (all ?? []).map((one) => ({ value: one.id, label: one.name }));
    return chosen && !found.some((one) => one.value === chosen)
      ? [...found, { value: chosen, label: t("gone") }]
      : found;
  };
  return (
    <li
      data-round={item.key}
      aria-label={name}
      className="surface-card grid gap-x-4 gap-y-3 p-4 sm:grid-cols-2 lg:grid-cols-4"
    >
      <div className="flex items-center justify-between gap-3 sm:col-span-2 lg:col-span-4">
        <span className="font-medium text-muted-foreground text-sm tabular-nums">
          {t("position", { position, count })}
        </span>
        <div className="flex gap-1">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            data-part="up"
            aria-label={t("up", { name })}
            disabled={index === 0}
            onClick={() => onShift(-1)}
          >
            <ArrowUp className="size-4" aria-hidden />
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            data-part="down"
            aria-label={t("down", { name })}
            disabled={position === count}
            onClick={() => onShift(1)}
          >
            <ArrowDown className="size-4" aria-hidden />
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            aria-label={t("remove", { name })}
            onClick={onRemove}
          >
            <Trash2 className="size-4" aria-hidden />
          </Button>
        </div>
      </div>
      <div className="grid content-start gap-1.5">
        <Label htmlFor={`${id}-name`}>{t("name")}</Label>
        <Input
          id={`${id}-name`}
          data-part="name"
          maxLength={80}
          value={item.name}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? `${id}-problem` : undefined}
          onChange={(event) => onChange({ name: event.target.value })}
        />
        {problem ? (
          <p id={`${id}-problem`} className="text-danger text-xs">
            {t(problem)}
          </p>
        ) : null}
      </div>
      <div className="grid content-start gap-1.5">
        <Label htmlFor={`${id}-kind`}>{t("kind")}</Label>
        <NativeSelect
          id={`${id}-kind`}
          value={item.kind}
          onChange={(event) => onChange({ kind: event.target.value as RoundKind })}
          options={ROUND_KINDS.map((kind) => ({ value: kind, label: t(`kinds.${kind}`) }))}
        />
      </div>
      {shared ? null : (
        <div className="grid content-start gap-1.5">
          <Label htmlFor={`${id}-owner`}>{t("owner")}</Label>
          <NativeSelect
            id={`${id}-owner`}
            value={item.ownerId}
            onChange={(event) => onChange({ ownerId: event.target.value })}
            options={[{ value: "", label: t("nobody") }, ...offered(choices?.people, item.ownerId)]}
          />
        </div>
      )}
      {item.kind === "ai_interview" && !shared ? (
        <div className="grid content-start gap-1.5">
          <Label htmlFor={`${id}-template`}>{t("template")}</Label>
          <NativeSelect
            id={`${id}-template`}
            value={item.templateId}
            onChange={(event) => onChange({ templateId: event.target.value })}
            options={[
              { value: "", label: t("jobTemplate") },
              ...offered(choices?.interview_templates, item.templateId),
            ]}
          />
        </div>
      ) : null}
      <div className="grid gap-1.5 sm:col-span-2 lg:col-span-4">
        <Label htmlFor={`${id}-instructions`}>{t("instructions")}</Label>
        <Textarea
          id={`${id}-instructions`}
          rows={2}
          maxLength={4000}
          value={item.instructions}
          onChange={(event) => onChange({ instructions: event.target.value })}
        />
      </div>
    </li>
  );
}
