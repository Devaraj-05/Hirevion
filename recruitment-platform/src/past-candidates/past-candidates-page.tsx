"use client";

import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  EmptyState,
  Input,
  Label,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, Users } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useRequestKeys } from "@/data/idempotency";
import { QueryFailed } from "@/data/query-failed";
import { keys as jobKeys, useJob } from "@/jobs/queries";
import { BODY_MAX, SUBJECT_MAX } from "@/messages/api";
import { unknownFields } from "@/messages/email-editor";
import { useMessageProblem } from "@/messages/problems";
import { CATEGORY_TONES, ELIGIBILITY_TONES } from "@/screening/evaluation-sheet";
import {
  type ContactKind,
  contactPastCandidate,
  findPastCandidates,
  type PastLetter,
  type PastMatch,
  pastKeys,
} from "./api";

const FIELDS = [
  "name",
  "first_name",
  "job",
  "company",
  "sender",
  "support_email",
  "portal_link",
] as const;

/**
 * Past candidates who fit a job (audit Q102; ADR-0144). Only people who agreed to be kept for
 * future jobs are here; an earlier decision is shown and counts for nothing. A person is written
 * to only when the recruiter sends the email they read here.
 */
export function PastCandidatesPage({ jobId }: { jobId: string }) {
  const t = useTranslations("pastCandidates");
  const job = useJob(jobId);
  const found = useQuery({
    queryKey: pastKeys.of(jobId),
    queryFn: () => findPastCandidates(jobId),
    // Each search is work for the database and is written in the audit log.
    refetchOnWindowFocus: false,
    staleTime: 60_000,
  });
  const [writing, setWriting] = useState<{ person: PastMatch; kind: ContactKind } | null>(null);
  const open = job.data?.status === "open";
  return (
    <div className="grid gap-6">
      <div className="grid gap-3">
        <Link
          href={`/jobs/${jobId}?tab=resumes`}
          className="-ml-1 flex w-fit items-center gap-0.5 text-accent text-sm hover:underline"
        >
          <ChevronLeft className="size-4" aria-hidden />
          {t("back")}
        </Link>
        <h1 className="text-balance font-semibold text-[1.875rem] leading-tight tracking-tight">
          {t("title")}
        </h1>
        <p className="max-w-[75ch] text-muted-foreground text-sm">
          {t("lead", { job: job.data?.title ?? t("thisJob") })}
        </p>
      </div>
      {found.isError ? (
        <QueryFailed onRetry={() => void found.refetch()} />
      ) : !found.data ? (
        <div className="grid gap-3">
          <p role="status" className="text-muted-foreground text-sm">
            {t("searching")}
          </p>
          <Skeleton className="h-40 w-full rounded-2xl" />
          <Skeleton className="h-40 w-full rounded-2xl" />
        </div>
      ) : found.data.items.length === 0 ? (
        <EmptyState icon={<Users />} title={t("empty")} description={t("emptyHint")} />
      ) : (
        <>
          <p className="text-sm">
            {t("found", { shown: found.data.items.length, total: found.data.total })}
          </p>
          {job.data && !open ? (
            <p role="note" className="rounded-lg bg-warning-subtle p-3 text-sm text-warning">
              {t("openFirst")}
            </p>
          ) : null}
          <ul className="surface-card divide-y divide-separator">
            {found.data.items.map((person) => (
              <Person
                key={person.candidate_id}
                person={person}
                open={open}
                onWrite={(kind) => setWriting({ person, kind })}
              />
            ))}
          </ul>
          <p className="max-w-[75ch] text-muted-foreground text-xs">{t("how")}</p>
          {writing ? (
            <LetterDialog
              key={`${writing.person.candidate_id} ${writing.kind}`}
              jobId={jobId}
              person={writing.person}
              kind={writing.kind}
              start={writing.kind === "invite" ? found.data.invite_letter : found.data.add_letter}
              onClose={() => setWriting(null)}
            />
          ) : null}
        </>
      )}
    </div>
  );
}

function Person({
  person,
  open,
  onWrite,
}: {
  person: PastMatch;
  open: boolean;
  onWrite: (kind: ContactKind) => void;
}) {
  const t = useTranslations("pastCandidates");
  const categories = useTranslations("screening.ranking.categories");
  const decisions = useTranslations("comparison.decisions");
  const format = useFormatter();
  const id = useId();
  const day = (value: string) => format.dateTime(new Date(value), { dateStyle: "medium" });
  const category = person.match_category as keyof typeof CATEGORY_TONES;
  return (
    <li aria-labelledby={id} className="grid gap-4 p-5 md:grid-cols-[minmax(0,1fr)_auto]">
      <div className="grid min-w-0 gap-3 text-sm">
        <div className="grid gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 id={id} className="font-semibold text-[1.0625rem]">
              {person.name}
            </h2>
            <span className="font-medium tabular-nums">{t("score", { score: person.score })}</span>
            {category in CATEGORY_TONES ? (
              <Badge tone={CATEGORY_TONES[category]}>{categories(category)}</Badge>
            ) : null}
            {person.eligibility === "pass" ? null : (
              <Badge tone={ELIGIBILITY_TONES[person.eligibility]}>
                {t(`eligibility.${person.eligibility}`)}
              </Badge>
            )}
          </div>
          {person.headline || person.location ? (
            <p className="text-muted-foreground">
              {[person.headline, person.location].filter(Boolean).join(", ")}
            </p>
          ) : null}
        </div>
        {person.reasons.length > 0 ? (
          <div className="grid gap-1">
            <h3 className="font-medium text-xs">{t("why")}</h3>
            <ul className="grid gap-1.5">
              {person.reasons.map((reason) => (
                <li key={reason.skill}>
                  <span className="font-medium">{reason.skill}</span>
                  {reason.months > 0 ? (
                    <span className="text-muted-foreground">
                      {" "}
                      {t("years", { years: Math.round((reason.months / 12) * 10) / 10 })}
                    </span>
                  ) : null}
                  {reason.status === "partial" ? (
                    <span className="text-muted-foreground"> {t("partly")}</span>
                  ) : null}
                  {reason.quote ? (
                    <q className="block text-muted-foreground text-xs">{reason.quote}</q>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {person.missing.length > 0 || person.gates.length > 0 ? (
          <p>
            <span className="font-medium">{t("notShown")}</span>{" "}
            {format.list([...new Set([...person.gates, ...person.missing])])}
          </p>
        ) : null}
        <dl className="grid gap-x-6 gap-y-1 text-muted-foreground text-xs sm:grid-cols-[auto_1fr]">
          <dt>{t("lastContact")}</dt>
          <dd>{person.last_contact ? day(person.last_contact) : t("never")}</dd>
          <dt>{t("agreedUntil")}</dt>
          <dd>{day(person.kept_until)}</dd>
          {person.earlier.length > 0 ? (
            <>
              <dt>{t("earlier")}</dt>
              <dd>
                <ul>
                  {person.earlier.map((one) => (
                    <li key={one.application_id}>
                      {t("earlierLine", {
                        job: one.job_title,
                        date: day(one.applied_at),
                        decision: decisions(one.decision),
                      })}
                    </li>
                  ))}
                </ul>
              </dd>
            </>
          ) : null}
        </dl>
      </div>
      <div className="grid content-start gap-2 md:w-48">
        {person.contact ? (
          <Badge tone={person.contact === "waiting" ? "info" : "neutral"} className="w-fit">
            {t(`contact.${person.contact}`)}
          </Badge>
        ) : null}
        {person.contact === null || person.contact === "waiting" ? (
          <>
            {person.contact === null ? (
              <Button
                size="sm"
                disabled={!open || !person.can_invite}
                aria-label={t("inviteName", { name: person.name })}
                onClick={() => onWrite("invite")}
              >
                {t("invite")}
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="secondary"
              disabled={!open || !person.can_email}
              aria-label={t("addName", { name: person.name })}
              onClick={() => onWrite("add")}
            >
              {t("add")}
            </Button>
            {!person.can_email ? (
              <p className="text-muted-foreground text-xs">{t("noEmail")}</p>
            ) : !person.can_invite ? (
              <p className="text-muted-foreground text-xs">{t("noAccount")}</p>
            ) : null}
          </>
        ) : null}
      </div>
    </li>
  );
}

/** The email before it goes: read, changed if need be, and sent. */
function LetterDialog({
  jobId,
  person,
  kind,
  start,
  onClose,
}: {
  jobId: string;
  person: PastMatch;
  kind: ContactKind;
  start: PastLetter;
  onClose: () => void;
}) {
  const t = useTranslations("pastCandidates.letter");
  const problems = useMessageProblem();
  const queryClient = useQueryClient();
  const keyFor = useRequestKeys();
  const id = useId();
  const [subject, setSubject] = useState(start.subject);
  const [body, setBody] = useState(start.body);
  const unknown = unknownFields(`${subject}\n${body}`, FIELDS);
  const wrong = subject.trim() === "" || body.trim() === "" || unknown.length > 0;
  const send = useMutation({
    mutationFn: () => {
      const request = { candidate_id: person.candidate_id, subject, body };
      return contactPastCandidate(jobId, kind, request, keyFor({ kind, ...request }));
    },
    onSuccess: () => {
      toast.success(t(`${kind}.done`, { name: person.name }), {});
      void queryClient.invalidateQueries({ queryKey: pastKeys.of(jobId) });
      if (kind === "add") void queryClient.invalidateQueries({ queryKey: jobKeys.job(jobId) });
      onClose();
    },
    onError: problems.show,
  });
  return (
    <Dialog open onOpenChange={(shown) => (shown ? undefined : onClose())}>
      <DialogContent
        className="w-[min(44rem,calc(100vw-2rem))]"
        title={t(`${kind}.title`, { name: person.name })}
        description={t(`${kind}.lead`)}
        closeLabel={t("cancel")}
      >
        <form
          method="post"
          noValidate
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (!wrong && !send.isPending) send.mutate();
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-subject`}>{t("subject")}</Label>
            <Input
              id={`${id}-subject`}
              value={subject}
              maxLength={SUBJECT_MAX}
              onChange={(event) => setSubject(event.target.value)}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-body`}>{t("text")}</Label>
            <Textarea
              id={`${id}-body`}
              rows={14}
              value={body}
              maxLength={BODY_MAX}
              aria-invalid={unknown.length > 0 ? true : undefined}
              aria-describedby={`${id}-note`}
              onChange={(event) => setBody(event.target.value)}
            />
            <p
              id={`${id}-note`}
              className={
                unknown.length > 0 ? "text-danger text-xs" : "text-muted-foreground text-xs"
              }
            >
              {unknown.length > 0
                ? t("unknown", { names: unknown.map((name) => `{{${name}}}`).join(", ") })
                : t("fields")}
            </p>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={wrong || send.isPending}>
              {t(`${kind}.send`)}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
