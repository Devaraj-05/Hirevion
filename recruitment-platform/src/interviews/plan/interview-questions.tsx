"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Dialog, DialogContent, EmptyState, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, CircleAlert, CircleCheck, FileQuestion, Lock, SearchX } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { useIdempotencyKey } from "@/data/idempotency";
import { QueryFailed } from "@/data/query-failed";
import { PageHeader } from "@/page/page-header";
import { getInterview, type Interview, interviewKeys } from "../assigned-api";
import { useInterviewWhen } from "../interview-when";
import { CodingTestsPanel } from "./coding-tests-panel";
import {
  addQuestion,
  approveQuestions,
  askForQuestionsAgain,
  bySkill,
  editQuestion,
  getQuestionPlan,
  moved,
  orderQuestions,
  type PlannedQuestion,
  planKey,
  type QuestionPlan,
  removeQuestion,
  replaceQuestion,
} from "./plan-api";
import { AddDialog, EditDialog, LibraryDialog } from "./question-dialogs";
import { QuestionItem } from "./question-item";

const PREPARING_MS = 3000;
/** Before these the questions can still be changed; afterwards the interview is what it was. */
const BEFORE: ReadonlySet<Interview["status"]> = new Set(["scheduled", "invited", "expired"]);

export interface PlanAccess {
  /** `questions.view`: choosing from the question library. */
  library: boolean;
  /** `questions.manage`: changing a coding question's tests and accepted approaches. */
  tests?: boolean;
}

type Asking = { kind: "edit" | "library" | "remove"; question: PlannedQuestion } | { kind: "add" };

/**
 * An interview's questions before it starts (C9, Q64): what will be asked, why each is there and
 * who approved them. A recruiter edits, replaces, removes, adds and reorders them, then approves.
 * Once the interview has started they can only be read, and the page says so.
 */
export function InterviewQuestions({ id, access }: { id: string; access: PlanAccess }) {
  const t = useTranslations("interviews.plan");
  const interview = useQuery({
    queryKey: interviewKeys.detail(id),
    queryFn: () => getInterview(id),
  });
  const plan = useQuery({
    queryKey: planKey(id),
    queryFn: () => getQuestionPlan(id),
    refetchInterval: (query) =>
      query.state.data?.status === "pending" && query.state.data.questions.length === 0
        ? PREPARING_MS
        : false,
  });
  const failed = interview.error ?? plan.error;
  const missing = isApiProblem(failed) && failed.status === 404;
  const back = (
    <Link
      href="/interviews?view=all"
      className="mb-3 inline-flex min-h-6 items-center gap-1 text-accent text-sm hover:underline"
    >
      <ChevronLeft className="size-4" aria-hidden />
      {t("back")}
    </Link>
  );
  if (failed && missing) {
    return (
      <>
        {back}
        <EmptyState icon={<SearchX />} title={t("notFound")} description={t("notFoundHint")} />
      </>
    );
  }
  if (failed) {
    return (
      <>
        {back}
        <QueryFailed
          onRetry={() => {
            void interview.refetch();
            void plan.refetch();
          }}
        />
      </>
    );
  }
  if (!interview.data || !plan.data) {
    return (
      <>
        {back}
        <div className="grid gap-4" aria-busy>
          <Skeleton className="h-12 w-80 max-w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      </>
    );
  }
  return (
    <>
      {back}
      <Questions interview={interview.data} plan={plan.data} access={access} />
    </>
  );
}

function Questions({
  interview,
  plan,
  access,
}: {
  interview: Interview;
  plan: QuestionPlan;
  access: PlanAccess;
}) {
  const t = useTranslations("interviews.plan");
  const when = useInterviewWhen();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const adding = useIdempotencyKey();
  const [asking, setAsking] = useState<Asking | null>(null);
  const [heard, setHeard] = useState("");
  const id = interview.id;

  function keep(next: QuestionPlan) {
    queryClient.setQueryData(planKey(id), next);
  }
  function failed(error: unknown) {
    // Someone else changed the questions, or the interview has started: show what is there now.
    if (isApiProblem(error) && ["plan-changed", "questions-locked"].includes(error.code)) {
      setAsking(null);
      void queryClient.invalidateQueries({ queryKey: planKey(id) });
      void queryClient.invalidateQueries({ queryKey: interviewKeys.detail(id) });
    }
    problems.show(error);
  }
  function done(message: string) {
    return (next: QuestionPlan) => {
      keep(next);
      setAsking(null);
      toast.success(message, {});
    };
  }
  const edit = useMutation({
    mutationFn: (input: { key: string; change: Parameters<typeof editQuestion>[2] }) =>
      editQuestion(id, input.key, input.change),
    onSuccess: done(t("edited")),
    onError: failed,
  });
  const replace = useMutation({
    mutationFn: (input: { key: string; library: string | null }) =>
      replaceQuestion(id, input.key, plan.version, input.library),
    onSuccess: done(t("replaced")),
    onError: failed,
  });
  const remove = useMutation({
    mutationFn: (key: string) => removeQuestion(id, key, plan.version),
    onSuccess: done(t("removed")),
    onError: failed,
  });
  const add = useMutation({
    mutationFn: (question: Omit<Parameters<typeof addQuestion>[1], "version">) =>
      addQuestion(id, { ...question, version: plan.version }, adding.current()),
    onSuccess: (next) => {
      adding.renew();
      done(t("added"))(next);
    },
    onError: (error) => {
      // A refused question is a new request once its words are changed.
      if (isApiProblem(error)) adding.renew();
      failed(error);
    },
  });
  const order = useMutation({
    mutationFn: (input: { skill: string; keys: string[]; said: string }) =>
      orderQuestions(id, { version: plan.version, skill: input.skill, keys: input.keys }),
    onSuccess: (next, input) => {
      keep(next);
      setHeard(input.said);
    },
    onError: failed,
  });
  const approve = useMutation({
    mutationFn: () => approveQuestions(id, plan.version),
    onSuccess: (next) => {
      done(plan.invitation_waits ? t("approvedInvited") : t("approvedToast"))(next);
      void queryClient.invalidateQueries({ queryKey: interviewKeys.list });
      void queryClient.invalidateQueries({ queryKey: interviewKeys.detail(id) });
    },
    onError: failed,
  });
  const busy =
    edit.isPending || replace.isPending || remove.isPending || order.isPending || approve.isPending;
  const groups = bySkill(plan.questions);
  const locked = !BEFORE.has(interview.status);
  const toApprove = plan.can_edit && plan.approval !== "approved" && plan.questions.length > 0;
  const testsOf = (question: PlannedQuestion) =>
    question.type === "coding" ? (
      <CodingTestsPanel id={id} canEdit={access.tests ?? false} />
    ) : undefined;

  return (
    <div className="grid gap-6">
      <div>
        <PageHeader
          title={t("title", { name: interview.candidate.name })}
          description={[interview.job_title, when(interview)].join(" · ")}
          actions={
            plan.can_edit ? (
              <>
                <Button
                  variant="secondary"
                  disabled={busy}
                  onClick={() => setAsking({ kind: "add" })}
                >
                  {t("add")}
                </Button>
                {toApprove ? (
                  <Button
                    variant={plan.approval === "not_needed" ? "secondary" : "primary"}
                    disabled={busy}
                    onClick={() => approve.mutate()}
                  >
                    {t("approve")}
                  </Button>
                ) : null}
              </>
            ) : null
          }
        />
        <Standing plan={plan} locked={locked} />
      </div>
      {/* Moves are heard as well as seen. */}
      <p className="sr-only" role="status">
        {heard}
      </p>
      {plan.status === "failed" ? (
        <CouldNotPrepare id={id} locked={locked} onAsked={keep} onError={failed} />
      ) : plan.questions.length === 0 && plan.pinned.length === 0 ? (
        plan.status === "pending" ? (
          <Preparing />
        ) : (
          <EmptyState icon={<FileQuestion />} title={t("none")} description={t("noneHint")} />
        )
      ) : (
        <div className="grid gap-6">
          {plan.pinned.length > 0 ? (
            <SkillGroup title={t("pinned")} hint={t("pinnedHint")} count={plan.pinned.length}>
              {plan.pinned.map((question) => (
                <QuestionItem key={question.key} question={question} tests={testsOf(question)} />
              ))}
            </SkillGroup>
          ) : null}
          {groups.map((group) => (
            <SkillGroup key={group.skill} title={group.skill} count={group.questions.length}>
              {group.questions.map((question, index) => (
                <QuestionItem
                  key={question.key}
                  question={question}
                  tests={testsOf(question)}
                  replacing={
                    replace.isPending &&
                    replace.variables.key === question.key &&
                    replace.variables.library === null
                  }
                  {...(plan.can_edit
                    ? {
                        actions: {
                          disabled: busy,
                          first: index === 0,
                          last: index === group.questions.length - 1,
                          library: access.library,
                          onEdit: () => setAsking({ kind: "edit", question }),
                          onReplace: () => replace.mutate({ key: question.key, library: null }),
                          onLibrary: () => setAsking({ kind: "library", question }),
                          onRemove: () => setAsking({ kind: "remove", question }),
                          onMove: (by: -1 | 1) => {
                            const keys = moved(group.questions, question.key, by);
                            if (!keys) return;
                            order.mutate({
                              skill: group.skill,
                              keys,
                              said: t("movedTo", {
                                place: index + 1 + by,
                                total: group.questions.length,
                              }),
                            });
                          },
                        },
                      }
                    : {})}
                />
              ))}
            </SkillGroup>
          ))}
        </div>
      )}
      {asking?.kind === "edit" ? (
        <EditDialog
          question={asking.question}
          pending={edit.isPending}
          onClose={() => setAsking(null)}
          onSave={(change) =>
            edit.mutate({ key: asking.question.key, change: { ...change, version: plan.version } })
          }
        />
      ) : null}
      {asking?.kind === "library" ? (
        <LibraryDialog
          question={asking.question}
          skills={plan.skills}
          pending={replace.isPending}
          onClose={() => setAsking(null)}
          onChoose={(library) => replace.mutate({ key: asking.question.key, library })}
        />
      ) : null}
      {asking?.kind === "add" ? (
        <AddDialog
          skills={plan.skills}
          canPick={access.library}
          pending={add.isPending}
          onClose={() => setAsking(null)}
          onAdd={(question) => add.mutate(question)}
        />
      ) : null}
      {asking?.kind === "remove" ? (
        <RemoveDialog
          question={asking.question}
          pending={remove.isPending}
          onRemove={() => remove.mutate(asking.question.key)}
          onClose={() => setAsking(null)}
        />
      ) : null}
    </div>
  );
}

/** Where the questions stand: to be approved, approved by whom, changed since, or settled
 * because the interview has started. */
function Standing({ plan, locked }: { plan: QuestionPlan; locked: boolean }) {
  const t = useTranslations("interviews.plan.standing");
  const format = useFormatter();
  const who =
    plan.approved_by && plan.approved_at
      ? {
          name: plan.approved_by.name,
          when: format.dateTime(new Date(plan.approved_at), {
            dateStyle: "medium",
            timeStyle: "short",
          }),
        }
      : null;
  if (plan.status !== "ready") return null;
  const waiting = plan.approval === "waiting" || plan.approval === "changed";
  const Icon = waiting ? CircleAlert : plan.approval === "approved" ? CircleCheck : Lock;
  if (!waiting && plan.approval !== "approved" && !locked) return null;
  return (
    <div className="flex items-start gap-3 rounded-xl bg-surface-muted px-4 py-3 text-sm">
      <Icon
        className={
          waiting
            ? "mt-0.5 size-4 shrink-0 text-warning"
            : plan.approval === "approved"
              ? "mt-0.5 size-4 shrink-0 text-success"
              : "mt-0.5 size-4 shrink-0 text-muted-foreground"
        }
        aria-hidden
      />
      <div className="grid gap-0.5">
        {waiting || plan.approval === "approved" ? (
          <p className="font-medium">
            {plan.approval === "approved" && who
              ? t("approvedBy", who)
              : t(plan.approval as "waiting" | "changed" | "approved")}
          </p>
        ) : null}
        {plan.approval === "changed" && who ? <p>{t("changedSince", who)}</p> : null}
        {plan.invitation_waits ? <p>{t("inviteWaits")}</p> : null}
        {locked ? <p>{t("locked")}</p> : null}
      </div>
    </div>
  );
}

function SkillGroup({
  title,
  hint,
  count,
  children,
}: {
  title: string;
  hint?: string;
  count: number;
  children: React.ReactNode;
}) {
  const t = useTranslations("interviews.plan");
  return (
    <section aria-label={title} className="grid gap-2">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <h2 className="font-semibold text-[1.0625rem]">{title}</h2>
        <span className="text-muted-foreground text-xs tabular-nums">{t("count", { count })}</span>
      </div>
      {hint ? <p className="text-muted-foreground text-sm">{hint}</p> : null}
      <ol className="surface-card divide-y divide-separator">{children}</ol>
    </section>
  );
}

function Preparing() {
  const t = useTranslations("interviews.plan");
  return (
    <div role="status" className="grid gap-3">
      <p className="text-muted-foreground text-sm">{t("preparing")}</p>
      <Skeleton className="h-20 w-full" />
      <Skeleton className="h-20 w-full" />
      <Skeleton className="h-20 w-full" />
    </div>
  );
}

function CouldNotPrepare({
  id,
  locked,
  onAsked,
  onError,
}: {
  id: string;
  locked: boolean;
  onAsked: (next: QuestionPlan) => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("interviews.plan");
  const again = useMutation({
    mutationFn: () => askForQuestionsAgain(id),
    onSuccess: onAsked,
    onError,
  });
  return (
    <EmptyState
      icon={<CircleAlert />}
      title={t("failed")}
      description={t("failedHint")}
      action={
        locked ? undefined : (
          <Button variant="secondary" disabled={again.isPending} onClick={() => again.mutate()}>
            {t("again")}
          </Button>
        )
      }
    />
  );
}

function RemoveDialog({
  question,
  pending,
  onRemove,
  onClose,
}: {
  question: PlannedQuestion;
  pending: boolean;
  onRemove: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("interviews.plan.removing");
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent title={t("title")} description={t("hint")} closeLabel={t("cancel")}>
        <p className="rounded-lg bg-surface-muted px-3 py-2 text-sm">{question.text}</p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button variant="danger" disabled={pending} onClick={onRemove}>
            {t("confirm")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
