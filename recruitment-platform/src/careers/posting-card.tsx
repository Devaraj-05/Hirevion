"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Button,
  Checkbox,
  IconButton,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { fieldErrors } from "@/data/problems";
import { QueryFailed } from "@/data/query-failed";
import { SwitchField } from "@/settings/fields";
import { SaveBar } from "@/settings/save-bar";
import {
  type CareersQuestion,
  careersKeys,
  getPosting,
  type JobPosting,
  type JobPostingBody,
  savePosting,
} from "./admin-api";

const KINDS = ["text", "choice", "number", "yes_no"] as const;
type Kind = (typeof KINDS)[number];
const MOST = 12;
const REFUSALS = [
  "required",
  "too-long",
  "options",
  "protected-topic",
  "date-passed",
  "no-salary",
] as const;

/** A question as it is written: its answers to choose from as one text, a line each. */
interface Draft {
  id: string;
  kind: Kind;
  label: string;
  required: boolean;
  options: string;
}

function draftOf(question: CareersQuestion): Draft {
  return {
    id: question.id,
    kind: question.kind,
    label: question.label,
    required: question.required ?? false,
    options: (question.options ?? []).join("\n"),
  };
}

function questionOf(draft: Draft): CareersQuestion {
  return {
    id: draft.id,
    kind: draft.kind,
    label: draft.label.trim(),
    required: draft.required,
    options:
      draft.kind === "choice"
        ? draft.options
            .split("\n")
            .map((option) => option.trim())
            .filter(Boolean)
        : [],
  };
}

/** An id no other question of this form has or had: an old answer never moves to a new one. */
function newId(): string {
  return crypto.randomUUID().replaceAll("-", "").slice(0, 12);
}

/** On a job's page (ADR-0151): whether anyone can see the job on the careers page, until when,
 * and what its form asks besides a name, an address and a resume. */
export function PostingCard({
  jobId,
  jobStatus,
  canEdit,
}: {
  jobId: string;
  jobStatus: string;
  canEdit: boolean;
}) {
  // Read again when the job's status changes: `shown` depends on it.
  const posting = useQuery({
    queryKey: [...careersKeys.posting(jobId), jobStatus],
    queryFn: () => getPosting(jobId),
  });
  const t = useTranslations("jobs.careers");
  const id = useId();
  return (
    <section aria-labelledby={id} className="surface-card grid gap-5 p-5">
      <div className="grid gap-1">
        <h2 id={id} className="font-semibold text-[1.0625rem]">
          {t("title")}
        </h2>
        <p className="text-muted-foreground text-sm">{t("hint")}</p>
      </div>
      {posting.data ? (
        <PostingForm posting={posting.data} jobStatus={jobStatus} canEdit={canEdit} />
      ) : posting.isError ? (
        <QueryFailed onRetry={() => void posting.refetch()} />
      ) : (
        <Skeleton className="h-16 w-full" />
      )}
    </section>
  );
}

function PostingForm({
  posting,
  jobStatus,
  canEdit,
}: {
  posting: JobPosting;
  jobStatus: string;
  canEdit: boolean;
}) {
  const t = useTranslations("jobs.careers");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [published, setPublished] = useState(posting.published);
  const [closesOn, setClosesOn] = useState(posting.closes_on ?? "");
  const [showSalary, setShowSalary] = useState(posting.show_salary);
  const [drafts, setDrafts] = useState(() => posting.questions.map(draftOf));
  const [refused, setRefused] = useState<Record<string, string>>({});

  const body: JobPostingBody = {
    published,
    closes_on: closesOn || null,
    show_salary: showSalary,
    questions: drafts.map(questionOf),
  };
  const saved: JobPostingBody = {
    published: posting.published,
    closes_on: posting.closes_on,
    show_salary: posting.show_salary,
    questions: posting.questions.map(draftOf).map(questionOf),
  };
  const changed = JSON.stringify(body) !== JSON.stringify(saved);

  const save = useMutation({
    mutationFn: () => savePosting(posting.job_id, body),
    onSuccess: (answer) => {
      queryClient.setQueryData([...careersKeys.posting(posting.job_id), jobStatus], answer);
      setDrafts(answer.questions.map(draftOf));
      toast.success(t("saved"), {});
    },
    onError: (error) => {
      const named = isApiProblem(error) ? Object.entries(fieldErrors(error)) : [];
      const known = isApiProblem(error) ? REFUSALS.find((code) => code === error.code) : undefined;
      if (named.length === 0) problems.show(error);
      else
        setRefused(
          Object.fromEntries(
            named.map(([field, detail]) => [field, known ? t(`problems.${known}`) : detail]),
          ),
        );
    },
  });

  const state = !posting.published
    ? null
    : posting.shown
      ? t("isShown")
      : posting.url === null
        ? t("pageOff")
        : jobStatus !== "open"
          ? t("notOpen")
          : t("pastDay");

  function change(index: number, part: Partial<Draft>) {
    setDrafts(drafts.map((draft, at) => (at === index ? { ...draft, ...part } : draft)));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    setRefused({});
    if (changed) save.mutate();
  }

  const note = (field: string) =>
    refused[field] ? <span className="text-danger text-xs">{refused[field]}</span> : null;

  return (
    <form method="post" noValidate onSubmit={submit} className="grid gap-5">
      <fieldset disabled={!canEdit} className="grid gap-5">
        <SwitchField
          label={t("published")}
          hint={state ?? undefined}
          checked={published}
          disabled={!canEdit}
          onChange={setPublished}
        />
        {posting.shown && posting.url ? (
          <a
            href={posting.url}
            target="_blank"
            rel="noopener"
            className="inline-flex min-h-6 w-fit items-center text-accent text-sm hover:underline"
          >
            {t("view")}
          </a>
        ) : null}
        {published || posting.questions.length > 0 ? (
          <>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-closes`}>{t("closesOn")}</Label>
              <Input
                id={`${id}-closes`}
                type="date"
                value={closesOn}
                aria-invalid={refused.closes_on ? true : undefined}
                aria-describedby={`${id}-closes-note`}
                onChange={(event) => setClosesOn(event.target.value)}
                className="w-48"
              />
              <p
                id={`${id}-closes-note`}
                className={
                  refused.closes_on ? "text-danger text-xs" : "text-muted-foreground text-xs"
                }
              >
                {refused.closes_on ?? t("closesHint")}
              </p>
            </div>
            <div className="grid gap-1">
              <SwitchField
                label={t("showSalary")}
                checked={showSalary}
                disabled={!canEdit}
                onChange={setShowSalary}
              />
              {note("show_salary")}
            </div>
            <div className="grid gap-3">
              <div className="grid gap-1">
                <h3 className="font-semibold text-[0.9375rem]">{t("questions")}</h3>
                <p className="text-muted-foreground text-sm">{t("questionsHint")}</p>
              </div>
              {drafts.map((draft, index) => (
                <QuestionFields
                  key={draft.id}
                  draft={draft}
                  number={index + 1}
                  canEdit={canEdit}
                  problem={(part) => refused[`questions.${index}.${part}`]}
                  onChange={(part) => change(index, part)}
                  onRemove={() => setDrafts(drafts.filter((_, at) => at !== index))}
                />
              ))}
              {canEdit && drafts.length < MOST ? (
                <div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() =>
                      setDrafts([
                        ...drafts,
                        { id: newId(), kind: "text", label: "", required: false, options: "" },
                      ])
                    }
                  >
                    <Plus aria-hidden />
                    {t("add")}
                  </Button>
                </div>
              ) : null}
            </div>
          </>
        ) : null}
      </fieldset>
      {canEdit ? (
        <SaveBar
          changed={changed}
          pending={save.isPending}
          problem={Object.keys(refused).length > 0}
        />
      ) : null}
    </form>
  );
}

function QuestionFields({
  draft,
  number,
  canEdit,
  problem,
  onChange,
  onRemove,
}: {
  draft: Draft;
  number: number;
  canEdit: boolean;
  problem: (part: "label" | "options") => string | undefined;
  onChange: (part: Partial<Draft>) => void;
  onRemove: () => void;
}) {
  const t = useTranslations("jobs.careers");
  const id = useId();
  const label = problem("label");
  const options = problem("options");
  return (
    <fieldset className="grid gap-3 rounded-lg border border-border p-4">
      <legend className="float-left w-full font-medium text-sm">{t("question", { number })}</legend>
      <div className="grid gap-3 sm:grid-cols-[1fr_14rem]">
        <div className="grid content-start gap-1.5">
          <Label htmlFor={`${id}-label`}>{t("label")}</Label>
          <Input
            id={`${id}-label`}
            value={draft.label}
            maxLength={300}
            aria-invalid={label ? true : undefined}
            aria-describedby={label ? `${id}-label-note` : undefined}
            onChange={(event) => onChange({ label: event.target.value })}
          />
          {label ? (
            <p id={`${id}-label-note`} className="text-danger text-xs">
              {label}
            </p>
          ) : null}
        </div>
        <div className="grid content-start gap-1.5">
          <Label htmlFor={`${id}-kind`}>{t("kind")}</Label>
          <NativeSelect
            id={`${id}-kind`}
            value={draft.kind}
            options={KINDS.map((kind) => ({ value: kind, label: t(`kinds.${kind}`) }))}
            onChange={(event) => onChange({ kind: event.target.value as Kind })}
          />
        </div>
      </div>
      {draft.kind === "choice" ? (
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-options`}>{t("options")}</Label>
          <Textarea
            id={`${id}-options`}
            value={draft.options}
            rows={4}
            aria-invalid={options ? true : undefined}
            aria-describedby={`${id}-options-note`}
            onChange={(event) => onChange({ options: event.target.value })}
          />
          <p
            id={`${id}-options-note`}
            className={options ? "text-danger text-xs" : "text-muted-foreground text-xs"}
          >
            {options ?? t("optionsHint")}
          </p>
        </div>
      ) : null}
      <div className="flex min-h-9 items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Checkbox
            id={`${id}-required`}
            checked={draft.required}
            disabled={!canEdit}
            onCheckedChange={(checked) => onChange({ required: checked === true })}
          />
          <Label htmlFor={`${id}-required`} className="font-normal">
            {t("required")}
          </Label>
        </div>
        {canEdit ? (
          <IconButton label={t("remove", { number })} icon={<Trash2 />} onClick={onRemove} />
        ) : null}
      </div>
    </fieldset>
  );
}
