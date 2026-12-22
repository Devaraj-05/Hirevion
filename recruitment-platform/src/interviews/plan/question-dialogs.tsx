"use client";

import {
  Button,
  Dialog,
  DialogContent,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  Textarea,
} from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useDeferredValue, useId, useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { DIFFICULTIES, type Difficulty, listQuestions } from "@/questions/api";
import { Segmented } from "@/ui/segmented";
import {
  ANSWER_KINDS,
  type AnswerKind,
  type FollowUps,
  type NewQuestion,
  type PlannedQuestion,
  WRITABLE_TYPES,
} from "./plan-api";

type Points = Record<AnswerKind, string>;
const NO_FOLLOW_UPS: Points = { strong: "", partial: "", weak: "" };

/** What a strong answer covers, one point a line. */
const lines = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

function followUpsOf(question: PlannedQuestion): Points {
  const found = { ...NO_FOLLOW_UPS };
  for (const rule of question.follow_ups) found[rule.when] = rule.prompt;
  return found;
}

/** The question's words, what a strong answer covers and what may be asked next. */
function WordingFields({
  text,
  onText,
  concepts,
  onConcepts,
  followUps,
  onFollowUps,
  textError,
  long = false,
}: {
  text: string;
  onText: (value: string) => void;
  concepts: string;
  onConcepts: (value: string) => void;
  followUps: Points;
  onFollowUps: (value: Points) => void;
  textError: string | null;
  long?: boolean;
}) {
  const t = useTranslations("interviews.plan.form");
  const id = useId();
  return (
    <>
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-text`}>{t("text")}</Label>
        <Textarea
          id={`${id}-text`}
          rows={long ? 8 : 3}
          maxLength={long ? 4000 : 1000}
          value={text}
          aria-invalid={textError ? true : undefined}
          aria-describedby={`${id}-text-note`}
          onChange={(event) => onText(event.target.value)}
        />
        <p
          id={`${id}-text-note`}
          className={textError ? "text-danger text-xs" : "text-muted-foreground text-xs"}
        >
          {textError ?? (long ? t("textHintCoding") : t("textHint"))}
        </p>
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-concepts`}>{t("concepts")}</Label>
        <Textarea
          id={`${id}-concepts`}
          rows={3}
          value={concepts}
          aria-describedby={`${id}-concepts-hint`}
          onChange={(event) => onConcepts(event.target.value)}
        />
        <p id={`${id}-concepts-hint`} className="text-muted-foreground text-xs">
          {t("conceptsHint")}
        </p>
      </div>
      {long ? null : (
        <fieldset className="grid gap-3">
          <legend className="mb-2 font-medium text-sm">{t("followUps")}</legend>
          {ANSWER_KINDS.map((kind) => (
            <div key={kind} className="grid gap-1.5">
              <Label htmlFor={`${id}-${kind}`} className="font-normal text-muted-foreground">
                {t(`after.${kind}`)}
              </Label>
              <Input
                id={`${id}-${kind}`}
                maxLength={500}
                value={followUps[kind]}
                onChange={(event) => onFollowUps({ ...followUps, [kind]: event.target.value })}
              />
            </div>
          ))}
        </fieldset>
      )}
    </>
  );
}

/** Changes a question's wording; what it asks about stays. Only what was changed is sent. */
export function EditDialog({
  question,
  pending,
  onSave,
  onClose,
}: {
  question: PlannedQuestion;
  pending: boolean;
  onSave: (change: { text?: string; expected_concepts?: string[]; follow_ups?: FollowUps }) => void;
  onClose: () => void;
}) {
  const t = useTranslations("interviews.plan.form");
  const before = { concepts: question.expected_concepts.join("\n"), after: followUpsOf(question) };
  const [text, setText] = useState(question.text);
  const [concepts, setConcepts] = useState(before.concepts);
  const [followUps, setFollowUps] = useState(before.after);
  const error = text.trim() ? null : t("textMissing");
  const points = lines(concepts);
  const change = {
    ...(text.trim() === question.text.trim() ? {} : { text: text.trim() }),
    ...(points.join("\n") === lines(before.concepts).join("\n")
      ? {}
      : { expected_concepts: points }),
    ...(ANSWER_KINDS.every((kind) => followUps[kind].trim() === before.after[kind].trim())
      ? {}
      : { follow_ups: followUps }),
  };
  const changed = Object.keys(change).length > 0;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!error && changed) onSave(change);
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("editTitle")}
        description={t("editHint")}
        closeLabel={t("cancel")}
        className="w-[min(40rem,calc(100vw-2rem))]"
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-5">
          <WordingFields
            text={text}
            onText={setText}
            concepts={concepts}
            onConcepts={setConcepts}
            followUps={followUps}
            onFollowUps={setFollowUps}
            textError={error}
            long={question.type === "coding"}
          />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={pending || !changed || Boolean(error)}>
              {pending ? t("checking") : t("save")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Adds a question: written here, or an approved one from the library. */
export function AddDialog({
  skills,
  canPick,
  pending,
  onAdd,
  onClose,
}: {
  skills: readonly string[];
  /** Whether the reader may read the question library. */
  canPick: boolean;
  pending: boolean;
  onAdd: (question: NewQuestion) => void;
  onClose: () => void;
}) {
  const t = useTranslations("interviews.plan.form");
  const names = useTranslations("questions");
  const id = useId();
  const [from, setFrom] = useState<"write" | "library">("write");
  const [skill, setSkill] = useState(skills[0] ?? "");
  const [difficulty, setDifficulty] = useState<Difficulty>("medium");
  const [type, setType] = useState<(typeof WRITABLE_TYPES)[number]>("technical");
  const [text, setText] = useState("");
  const [concepts, setConcepts] = useState("");
  const [followUps, setFollowUps] = useState(NO_FOLLOW_UPS);
  const [tried, setTried] = useState(false);
  const error = tried && !text.trim() ? t("textMissing") : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    if (!text.trim() || !skill) return;
    onAdd({
      skill,
      difficulty,
      type,
      text: text.trim(),
      expected_concepts: lines(concepts),
      follow_ups: followUps,
    });
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("addTitle")}
        closeLabel={t("cancel")}
        className="w-[min(40rem,calc(100vw-2rem))]"
      >
        {canPick ? (
          <div>
            <Segmented
              label={t("from")}
              value={from}
              onChange={setFrom}
              options={[
                { value: "write", label: t("write") },
                { value: "library", label: t("library") },
              ]}
            />
          </div>
        ) : null}
        {from === "library" ? (
          <LibraryPicker
            skills={skills}
            coding={false}
            pending={pending}
            onChoose={(chosen) => onAdd({ library_question_id: chosen } as NewQuestion)}
            onClose={onClose}
          />
        ) : (
          <form method="post" noValidate onSubmit={submit} className="grid gap-5">
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-skill`}>{t("skill")}</Label>
                <NativeSelect
                  id={`${id}-skill`}
                  value={skill}
                  onChange={(event) => setSkill(event.target.value)}
                  options={skills.map((one) => ({ value: one, label: one }))}
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-level`}>{t("level")}</Label>
                <NativeSelect
                  id={`${id}-level`}
                  value={difficulty}
                  onChange={(event) => setDifficulty(event.target.value as Difficulty)}
                  options={DIFFICULTIES.map((one) => ({
                    value: one,
                    label: names(`difficulties.${one}`),
                  }))}
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-type`}>{t("type")}</Label>
                <NativeSelect
                  id={`${id}-type`}
                  value={type}
                  onChange={(event) => setType(event.target.value as typeof type)}
                  options={WRITABLE_TYPES.map((one) => ({
                    value: one,
                    label: names(`types.${one}`),
                  }))}
                />
              </div>
            </div>
            <WordingFields
              text={text}
              onText={setText}
              concepts={concepts}
              onConcepts={setConcepts}
              followUps={followUps}
              onFollowUps={setFollowUps}
              textError={error}
            />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onClose}>
                {t("cancel")}
              </Button>
              <Button type="submit" disabled={pending}>
                {pending ? t("checking") : t("add")}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Puts an approved library question in a question's place. */
export function LibraryDialog({
  question,
  skills,
  pending,
  onChoose,
  onClose,
}: {
  question: PlannedQuestion;
  skills: readonly string[];
  pending: boolean;
  onChoose: (libraryQuestionId: string) => void;
  onClose: () => void;
}) {
  const t = useTranslations("interviews.plan.form");
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("replaceTitle")}
        description={question.text}
        closeLabel={t("cancel")}
        className="w-[min(40rem,calc(100vw-2rem))]"
      >
        <LibraryPicker
          skills={skills}
          first={question.skill}
          coding={question.type === "coding"}
          pending={pending}
          onChoose={onChoose}
          onClose={onClose}
        />
      </DialogContent>
    </Dialog>
  );
}

const PICKER_LIMIT = 50;

/** The library's approved questions about one of the interview's skills, to choose one. */
function LibraryPicker({
  skills,
  first,
  coding,
  pending,
  onChoose,
  onClose,
}: {
  skills: readonly string[];
  first?: string;
  /** Whether a coding question is wanted: only one can stand in a coding question's place. */
  coding: boolean;
  pending: boolean;
  onChoose: (id: string) => void;
  onClose: () => void;
}) {
  const t = useTranslations("interviews.plan.form");
  const names = useTranslations("questions");
  const id = useId();
  const [skill, setSkill] = useState(first ?? skills[0] ?? "");
  const [search, setSearch] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const q = useDeferredValue(search.trim());
  const query = {
    status: "approved" as const,
    skill,
    ...(coding ? { type: "coding" as const } : {}),
    q,
    limit: PICKER_LIMIT,
  };
  const found = useQuery({
    queryKey: ["questions", "picker", query],
    queryFn: () => listQuestions(query),
    placeholderData: keepPreviousData,
  });
  const items = (found.data?.items ?? []).filter((one) => (one.type === "coding") === coding);
  return (
    <form
      method="post"
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (chosen) onChoose(chosen);
      }}
    >
      <div className="grid gap-4 sm:grid-cols-[12rem_minmax(0,1fr)]">
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-skill`}>{t("skill")}</Label>
          <NativeSelect
            id={`${id}-skill`}
            value={skill}
            onChange={(event) => {
              setSkill(event.target.value);
              setChosen(null);
            }}
            options={skills.map((one) => ({ value: one, label: one }))}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-search`}>{t("search")}</Label>
          <Input
            id={`${id}-search`}
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
      </div>
      {found.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : found.isError ? (
        <QueryFailed onRetry={() => void found.refetch()} />
      ) : items.length === 0 ? (
        <p className="py-6 text-center text-muted-foreground text-sm">{t("noneFound")}</p>
      ) : (
        <fieldset className="grid max-h-72 min-w-0 overflow-y-auto rounded-lg border border-border">
          <legend className="sr-only">{t("choose")}</legend>
          {items.map((one) => (
            <label
              key={one.id}
              className="flex min-h-11 cursor-pointer items-start gap-3 border-separator border-b px-3 py-2.5 last:border-b-0 hover:bg-surface-muted"
            >
              <input
                type="radio"
                name={`${id}-question`}
                value={one.id}
                checked={chosen === one.id}
                onChange={() => setChosen(one.id)}
                className="mt-1 accent-accent"
              />
              <span className="grid min-w-0 gap-0.5">
                <span className="text-sm">{one.text}</span>
                <span className="text-muted-foreground text-xs">
                  {`${names(`difficulties.${one.difficulty}`)} · ${names(`types.${one.type}`)}`}
                </span>
              </span>
            </label>
          ))}
        </fieldset>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onClose}>
          {t("cancel")}
        </Button>
        <Button type="submit" disabled={pending || chosen === null}>
          {pending ? t("checking") : t("use")}
        </Button>
      </div>
    </form>
  );
}
