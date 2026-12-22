"use client";

import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  Input,
  Label,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import { interviewKeys } from "@/interviews/assigned-api";
import { evaluationKeys, saveMyScores } from "@/interviews/evaluation-api";
import {
  DIMENSIONS,
  draftFrom,
  type ScoreDraft,
  type ValidatedScores,
  validateScores,
} from "@/interviews/evaluation-model";
import {
  cancelScoreSheet,
  getMyScoreSheet,
  type ScoreSheet,
  type SheetQuestion,
  scoringKeys,
  submitMyScoreSheet,
} from "./api";

/** After scoring ends either way, everything that was hidden may be read again. */
function useReveal(id: string) {
  const queryClient = useQueryClient();
  return () => {
    for (const queryKey of [
      interviewKeys.detail(id),
      interviewKeys.list,
      evaluationKeys.detail(id),
      evaluationKeys.mine(id),
      scoringKeys.waiting,
      scoringKeys.sheets(id),
      ["review"],
      ["reports"],
    ]) {
      void queryClient.invalidateQueries({ queryKey });
    }
  };
}

/**
 * Scoring an interview by oneself (Q73): each answer as it was transcribed and the eight parts
 * of a score, with no other score in sight, the AI's included. Answers are saved one at a time;
 * sending the whole sheet settles it and opens the evaluation.
 */
export function BlindForm({ id }: { id: string }) {
  const t = useTranslations("scoring.form");
  const sheet = useQuery({
    queryKey: scoringKeys.mine(id),
    queryFn: () => getMyScoreSheet(id),
    // The form holds what is being typed: nothing else changes this sheet.
    staleTime: Number.POSITIVE_INFINITY,
    refetchOnWindowFocus: false,
  });
  if (sheet.isPending) {
    return (
      <div className="grid gap-4" aria-busy>
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (!sheet.data) return <QueryFailed onRetry={() => void sheet.refetch()} />;
  if (sheet.data.questions.length === 0) {
    return (
      <div className="surface-card grid justify-items-start gap-3 px-5 py-4 text-sm">
        <p>{t("nothing")}</p>
        <StopButton id={id} sheet={sheet.data} />
      </div>
    );
  }
  return <Sheet id={id} sheet={sheet.data} />;
}

interface Draft {
  scores: ScoreDraft;
  note: string;
}

function Sheet({ id, sheet }: { id: string; sheet: ScoreSheet }) {
  const t = useTranslations("scoring.form");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const reveal = useReveal(id);
  const [confirming, setConfirming] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, Draft>>(() =>
    Object.fromEntries(
      sheet.questions.map((question) => {
        const own = sheet.scores.find((score) => score.question_id === question.question_id);
        return [
          question.question_id,
          { scores: draftFrom(own?.dimensions), note: own?.note ?? "" },
        ];
      }),
    ),
  );
  const [changed, setChanged] = useState<ReadonlySet<string>>(new Set());
  const checked = Object.fromEntries(
    Object.entries(drafts).map(([key, draft]) => [key, validateScores(draft.scores)]),
  );
  const scored = sheet.questions.filter(
    (question) => checked[question.question_id]?.ok && !changed.has(question.question_id),
  ).length;

  async function saveOne(questionId: string) {
    const scores = checked[questionId]?.scores as Record<string, number>;
    const saved = await saveMyScores(id, questionId, scores, drafts[questionId]?.note ?? "");
    queryClient.setQueryData<ScoreSheet>(scoringKeys.mine(id), (now) =>
      now
        ? {
            ...now,
            scores: [...now.scores.filter((score) => score.question_id !== questionId), saved],
            missing: now.missing.filter((one) => one !== questionId),
          }
        : now,
    );
    setChanged((now) => new Set([...now].filter((one) => one !== questionId)));
  }
  const save = useMutation({ mutationFn: saveOne, onError: problems.show });
  const submit = useMutation({
    mutationFn: () => submitMyScoreSheet(id),
    onSuccess: () => {
      setConfirming(false);
      toast.success(t("sent"), {});
      reveal();
    },
    onError: (error) => {
      setConfirming(false);
      problems.show(error);
    },
  });
  const all = sheet.questions.length;
  return (
    <div className="grid gap-4">
      <div className="surface-card grid gap-2 px-5 py-4 text-sm">
        <h3 className="font-semibold text-[1.0625rem]">{t("title")}</h3>
        <p className="text-muted-foreground">{t("intro")}</p>
      </div>
      <ol className="grid gap-4">
        {sheet.questions.map((question, index) => (
          <QuestionScores
            key={question.question_id}
            question={question}
            number={index + 1}
            draft={drafts[question.question_id] ?? { scores: {}, note: "" }}
            checked={checked[question.question_id] ?? { scores: {}, errors: {}, ok: false }}
            changed={changed.has(question.question_id)}
            saving={save.isPending && save.variables === question.question_id}
            onChange={(draft) => {
              setDrafts((now) => ({ ...now, [question.question_id]: draft }));
              setChanged((now) => new Set(now).add(question.question_id));
            }}
            onSave={() => save.mutate(question.question_id)}
          />
        ))}
      </ol>
      <div className="chrome sticky bottom-0 z-10 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border px-5 py-3">
        <p role="status" className="text-sm tabular-nums">
          {t("progress", { scored, total: all })}
        </p>
        <div className="flex flex-wrap gap-2">
          <StopButton id={id} sheet={sheet} />
          <Button disabled={scored < all || submit.isPending} onClick={() => setConfirming(true)}>
            {t("send")}
          </Button>
        </div>
      </div>
      {confirming ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setConfirming(false))}>
          <DialogContent
            title={t("sendTitle")}
            description={t("sendHint")}
            closeLabel={t("cancel")}
          >
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConfirming(false)}>
                {t("cancel")}
              </Button>
              <Button disabled={submit.isPending} onClick={() => submit.mutate()}>
                {t("sendConfirm")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}

function QuestionScores({
  question,
  number,
  draft,
  checked,
  changed,
  saving,
  onChange,
  onSave,
}: {
  question: SheetQuestion;
  number: number;
  draft: Draft;
  checked: ValidatedScores;
  changed: boolean;
  saving: boolean;
  onChange: (draft: Draft) => void;
  onSave: () => void;
}) {
  const t = useTranslations("scoring.form");
  const names = useTranslations("interviews.evaluation");
  const id = useId();
  const saved = checked.ok && !changed;
  function submit(event: FormEvent) {
    event.preventDefault();
    if (checked.ok && changed) onSave();
  }
  return (
    <li className="surface-card grid gap-4 px-5 py-4">
      <div className="grid gap-1.5">
        {question.parent_question ? (
          <p className="text-muted-foreground text-xs">
            {t("followUpTo", { question: question.parent_question })}
          </p>
        ) : null}
        <h4 id={`${id}-question`} className="font-medium">
          {`${number}. ${question.text}`}
        </h4>
        <div className="grid gap-1 rounded-lg bg-surface-muted px-4 py-3 text-sm">
          <p className="font-medium text-muted-foreground text-xs">{t("answer")}</p>
          <p className="whitespace-pre-wrap break-words">{question.answer}</p>
        </div>
        {question.expected_concepts.length > 0 ? (
          <details className="text-sm">
            <summary className="inline-flex min-h-6 w-fit cursor-pointer items-center text-accent text-xs hover:underline">
              {t("covers")}
            </summary>
            <ul className="list-disc pt-1 pl-5 text-muted-foreground">
              {question.expected_concepts.map((concept) => (
                <li key={concept}>{concept}</li>
              ))}
            </ul>
          </details>
        ) : null}
      </div>
      <form method="post" noValidate onSubmit={submit} className="grid gap-4">
        <fieldset className="grid gap-3" aria-describedby={`${id}-hint`}>
          <legend className="sr-only">{t("scoresFor", { question: question.text })}</legend>
          <p id={`${id}-hint`} className="text-muted-foreground text-xs">
            {t("hint")}
          </p>
          <div className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
            {DIMENSIONS.map((dimension) => {
              const error = checked.errors[dimension];
              return (
                <div key={dimension} className="grid content-start gap-1">
                  <Label htmlFor={`${id}-${dimension}`} className="font-normal text-xs">
                    {names(`dimensions.${dimension}`)}
                  </Label>
                  <Input
                    id={`${id}-${dimension}`}
                    inputMode="decimal"
                    autoComplete="off"
                    value={draft.scores[dimension] ?? ""}
                    aria-invalid={error ? true : undefined}
                    aria-describedby={error ? `${id}-${dimension}-error` : undefined}
                    onChange={(event) =>
                      onChange({
                        ...draft,
                        scores: { ...draft.scores, [dimension]: event.target.value },
                      })
                    }
                  />
                  {error ? (
                    <p id={`${id}-${dimension}-error`} className="text-danger text-xs">
                      {names(`errors.${error}`)}
                    </p>
                  ) : null}
                </div>
              );
            })}
          </div>
        </fieldset>
        <div className="grid gap-1">
          <Label htmlFor={`${id}-note`} className="font-normal text-xs">
            {t("note")}
          </Label>
          <Textarea
            id={`${id}-note`}
            rows={2}
            maxLength={1000}
            value={draft.note}
            onChange={(event) => onChange({ ...draft, note: event.target.value })}
          />
        </div>
        <div className="flex items-center gap-3">
          <Button
            type="submit"
            size="sm"
            variant="secondary"
            aria-describedby={`${id}-question`}
            disabled={!checked.ok || !changed || saving}
          >
            {t("save")}
          </Button>
          {saved ? (
            <Badge tone="success">
              <CircleCheck className="size-3" aria-hidden />
              {t("saved")}
            </Badge>
          ) : null}
        </div>
      </form>
    </li>
  );
}

/** Taking one's own sheet back: the scores on it go, and the evaluation opens. */
function StopButton({ id, sheet }: { id: string; sheet: ScoreSheet }) {
  const t = useTranslations("scoring.form");
  const problems = useAdminProblem();
  const reveal = useReveal(id);
  const [asking, setAsking] = useState(false);
  const stop = useMutation({
    mutationFn: () => cancelScoreSheet(id, sheet.id),
    onSuccess: () => {
      setAsking(false);
      toast.success(t("stopped"), {});
      reveal();
    },
    onError: problems.show,
  });
  return (
    <>
      <Button variant="ghost" onClick={() => setAsking(true)}>
        {t("stop")}
      </Button>
      {asking ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setAsking(false))}>
          <DialogContent
            title={t("stopTitle")}
            description={t("stopHint")}
            closeLabel={t("cancel")}
          >
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setAsking(false)}>
                {t("cancel")}
              </Button>
              <Button variant="danger" disabled={stop.isPending} onClick={() => stop.mutate()}>
                {t("stopConfirm")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </>
  );
}
