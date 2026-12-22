"use client";

import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  Label,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CirclePlay } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, type ReactNode, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { type EvaluationBody, evaluationKeys, getEvaluation } from "@/interviews/evaluation-api";
import {
  type CandidateQuestion,
  getTranscript,
  handleCandidateQuestion,
  sessionKeys,
  type Transcript,
} from "@/interviews/session-api";
import { useEvidenceJump } from "@/review/jump-context";
import { clock } from "@/review/sync";

/** Where the candidate answered a question, by the words speech recognition was least sure of;
 * null when nothing they said is kept for it. */
export function listenFrom(transcript: Transcript, questionId: string): number | null {
  const said = transcript.segments.filter(
    (segment) => segment.speaker === "candidate" && segment.question_id === questionId,
  );
  const [first, ...rest] = said;
  if (!first) return null;
  const unsure = rest.reduce(
    (worst, segment) => ((segment.confidence ?? 1) < (worst.confidence ?? 1) ? segment : worst),
    first,
  );
  return unsure.start_ms;
}

/** Answers with several signs together that they were written or read out. One weak sign alone
 * is not brought up (ADR-0106). */
function toReadAgain(transcript: Transcript) {
  return transcript.questions.flatMap((question) =>
    question.answers.flatMap((answer) =>
      answer.integrity?.level === "review"
        ? [
            {
              key: `${question.id}-${answer.created_at}`,
              questionId: question.id,
              question: question.text,
              reasons: answer.integrity.reasons,
            },
          ]
        : [],
    ),
  );
}

/** The answers speech recognition was unsure of (Q76), in the order they were asked. */
function toListenTo(evaluation: EvaluationBody | null | undefined, transcript: Transcript) {
  const low = new Set(evaluation?.transcript_confidence?.low ?? []);
  return transcript.questions.filter((question) => low.has(question.id));
}

/**
 * What a person should look at before deciding (C9), at the top of the summary: questions the
 * candidate asked that need a reply (Q57), answers speech recognition wasn't sure of (Q76), and
 * answers with several signs of help (Q66). It's never a verdict and no score uses it. Nothing
 * shows when there is nothing to check.
 */
export function WorthChecking({ id, canManage }: { id: string; canManage: boolean }) {
  const t = useTranslations("evaluation.attention");
  const transcript = useQuery({
    queryKey: sessionKeys.transcript(id),
    queryFn: () => getTranscript(id),
  });
  const evaluation = useQuery({
    queryKey: evaluationKeys.detail(id),
    queryFn: () => getEvaluation(id),
  });
  if (!transcript.data) return null;
  const data = transcript.data;
  const asked = data.candidate_questions ?? [];
  const listen = toListenTo(evaluation.data?.evaluation, data);
  const again = toReadAgain(data);
  if (asked.length === 0 && listen.length === 0 && again.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-6 text-sm">
        {asked.length > 0 ? <Asked id={id} asked={asked} canManage={canManage} /> : null}
        {listen.length > 0 ? (
          <Part title={t("listen.title", { count: listen.length })} hint={t("listen.hint")}>
            <ul className="grid gap-2">
              {listen.map((question) => (
                <Moment key={question.id} text={question.text} at={listenFrom(data, question.id)} />
              ))}
            </ul>
          </Part>
        ) : null}
        {again.length > 0 ? (
          <Part title={t("again.title", { count: again.length })} hint={t("again.hint")}>
            <ul className="grid gap-3">
              {again.map((answer) => (
                <Moment
                  key={answer.key}
                  text={answer.question}
                  at={listenFrom(data, answer.questionId)}
                >
                  <ul className="list-disc pl-5 text-muted-foreground">
                    {answer.reasons.map((sign) => (
                      <li key={sign.signal}>{sign.detail}</li>
                    ))}
                  </ul>
                </Moment>
              ))}
            </ul>
          </Part>
        ) : null}
      </CardContent>
    </Card>
  );
}

function Part({ title, hint, children }: { title: string; hint: string; children: ReactNode }) {
  return (
    <section className="grid gap-2">
      <div className="grid gap-0.5">
        <h3 className="font-medium">{title}</h3>
        <p className="text-muted-foreground">{hint}</p>
      </div>
      {children}
    </section>
  );
}

/** A question with a way to hear its answer in the recording. */
function Moment({ text, at, children }: { text: string; at: number | null; children?: ReactNode }) {
  const t = useTranslations("evaluation.attention");
  const jump = useEvidenceJump();
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1.5">
      <div className="grid min-w-0 flex-1 basis-64 gap-1">
        <p>{text}</p>
        {children}
      </div>
      {at !== null && jump ? (
        <Button
          size="sm"
          variant="secondary"
          aria-label={t("listenTo", { time: clock(at), question: text })}
          onClick={() => jump(at)}
        >
          <CirclePlay aria-hidden />
          {t("listenFrom", { time: clock(at) })}
        </Button>
      ) : null}
    </li>
  );
}

/** What the candidate asked that the interviewer couldn't answer: a person replies, then says
 * so here. The ones already handled fold away. */
function Asked({
  id,
  asked,
  canManage,
}: {
  id: string;
  asked: readonly CandidateQuestion[];
  canManage: boolean;
}) {
  const t = useTranslations("evaluation.attention.asked");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [handling, setHandling] = useState<CandidateQuestion | null>(null);
  const open = asked.filter((question) => question.status === "open");
  const handled = asked.filter((question) => question.status !== "open");
  const save = useMutation({
    mutationFn: (input: { question: CandidateQuestion; answer: string | null; open?: boolean }) =>
      handleCandidateQuestion(id, input.question.id, {
        status: input.open ? "open" : input.answer ? "answered" : "closed",
        answer: input.answer,
      }),
    onSuccess: (saved, input) => {
      queryClient.setQueryData<Transcript>(sessionKeys.transcript(id), (now) =>
        now
          ? {
              ...now,
              candidate_questions: (now.candidate_questions ?? []).map((one) =>
                one.id === saved.id ? saved : one,
              ),
            }
          : now,
      );
      setHandling(null);
      toast.success(input.open ? t("reopened") : t("handledToast"), {});
    },
    onError: problems.show,
  });
  return (
    <Part
      title={open.length > 0 ? t("title", { count: open.length }) : t("none")}
      hint={open.length > 0 ? t("hint") : t("noneHint")}
    >
      {open.length > 0 ? (
        <ul className="grid gap-2">
          {open.map((question) => (
            <li
              key={question.id}
              className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1.5"
            >
              <p className="min-w-0 flex-1 basis-64">{question.text}</p>
              {canManage ? (
                <Button
                  size="sm"
                  variant="secondary"
                  aria-label={t("handleOne", { question: question.text })}
                  onClick={() => setHandling(question)}
                >
                  {t("handle")}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {handled.length > 0 ? (
        <details>
          <summary className="inline-flex min-h-6 w-fit cursor-pointer items-center text-accent hover:underline">
            {t("handled", { count: handled.length })}
          </summary>
          <ul className="grid gap-3 pt-2">
            {handled.map((question) => (
              <li
                key={question.id}
                className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1"
              >
                <div className="grid min-w-0 flex-1 basis-64 gap-0.5">
                  <p>{question.text}</p>
                  {question.answer ? <p>{t("told", { answer: question.answer })}</p> : null}
                  {question.handled_by_name && question.handled_at ? (
                    <p className="text-muted-foreground text-xs">
                      {t("by", {
                        name: question.handled_by_name,
                        when: format.dateTime(new Date(question.handled_at), {
                          dateStyle: "medium",
                          timeStyle: "short",
                        }),
                      })}
                    </p>
                  ) : null}
                </div>
                {canManage ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={save.isPending}
                    aria-label={t("reopenOne", { question: question.text })}
                    onClick={() => save.mutate({ question, answer: null, open: true })}
                  >
                    {t("reopen")}
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {handling ? (
        <HandleDialog
          question={handling}
          pending={save.isPending}
          onClose={() => setHandling(null)}
          onSave={(answer) => save.mutate({ question: handling, answer })}
        />
      ) : null}
    </Part>
  );
}

function HandleDialog({
  question,
  pending,
  onSave,
  onClose,
}: {
  question: CandidateQuestion;
  pending: boolean;
  onSave: (answer: string | null) => void;
  onClose: () => void;
}) {
  const t = useTranslations("evaluation.attention.asked");
  const id = useId();
  const [answer, setAnswer] = useState("");
  function submit(event: FormEvent) {
    event.preventDefault();
    onSave(answer.trim() || null);
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("dialogTitle")}
        description={t("dialogHint")}
        closeLabel={t("cancel")}
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-4">
          <p className="rounded-lg bg-surface-muted px-3 py-2 text-sm">{question.text}</p>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-answer`}>{t("answer")}</Label>
            <Textarea
              id={`${id}-answer`}
              rows={3}
              maxLength={2000}
              value={answer}
              aria-describedby={`${id}-answer-hint`}
              onChange={(event) => setAnswer(event.target.value)}
            />
            <p id={`${id}-answer-hint`} className="text-muted-foreground text-xs">
              {t("answerHint")}
            </p>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={pending}>
              {t("confirm")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
