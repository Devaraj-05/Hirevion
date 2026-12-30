"use client";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  Label,
  Skeleton,
  Switch,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { TriangleAlert } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import {
  approveCandidateReport,
  type CandidateReport,
  type CandidateReportItem,
  FEEDBACK_ITEMS,
  FEEDBACK_LENGTH,
  type FeedbackDrafts,
  type FeedbackItem,
  type FeedbackWarning,
  getCandidateReport,
  reportKeys,
  saveCandidateReport,
  withdrawCandidateReport,
} from "@/reports/api";

const TONES = {
  none: "neutral",
  draft: "neutral",
  released: "success",
  withdrawn: "warning",
} as const;

/**
 * What the candidate may read about their interview (Q83, PRD §99). A person switches each part
 * on or off and edits its words, sees exactly what the candidate will see, and approves it; the
 * AI's drafts are never sent on their own. Approved feedback can be withdrawn with a reason.
 */
export function CandidateFeedback({
  id,
  name,
  canRelease,
}: {
  id: string;
  name: string;
  canRelease: boolean;
}) {
  const t = useTranslations("evaluation.feedback");
  const report = useQuery({
    queryKey: reportKeys.candidate(id),
    queryFn: () => getCandidateReport(id),
  });
  if (report.isPending) return <Skeleton className="h-64 w-full" />;
  if (!report.data) return <QueryFailed onRetry={() => void report.refetch()} />;
  const data = report.data;
  if (!data.ready) {
    return <p className="surface-card px-5 py-4 text-muted-foreground text-sm">{t("notReady")}</p>;
  }
  return data.status === "released" ? (
    <Shared id={id} name={name} report={data} canRelease={canRelease} />
  ) : (
    // Withdrawn feedback was `Shared` before, so the editor starts from what the server holds. It
    // stays the same one when its first save makes a draft: it is about to ask "Share this?".
    <Editor id={id} name={name} report={data} canRelease={canRelease} />
  );
}

/** The item's own name in the reader's language; the server's title is what the candidate reads. */
function useItemName() {
  const t = useTranslations("settings.candidateFeedback.items");
  return (item: { key: string; title: string }) =>
    (FEEDBACK_ITEMS as readonly string[]).includes(item.key)
      ? t(item.key as FeedbackItem)
      : item.title;
}

function draftsOf(report: CandidateReport): FeedbackDrafts {
  return Object.fromEntries(
    report.items.map((item) => [item.key, { text: item.text, include: item.include }]),
  );
}

function Editor({
  id,
  name,
  report,
  canRelease,
}: {
  id: string;
  name: string;
  report: CandidateReport;
  canRelease: boolean;
}) {
  const t = useTranslations("evaluation.feedback");
  const nameOf = useItemName();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [drafts, setDrafts] = useState(() => draftsOf(report));
  const [confirming, setConfirming] = useState(false);
  const saved = draftsOf(report);
  const changed = report.items.some(
    (item) =>
      drafts[item.key]?.text !== saved[item.key]?.text ||
      drafts[item.key]?.include !== saved[item.key]?.include,
  );
  // Exactly what would be shared now: the parts that are on, allowed and not empty.
  const preview = report.items.flatMap((item) => {
    const draft = drafts[item.key];
    return item.allowed && draft?.include && draft.text.trim()
      ? [{ key: item.key, title: item.title, text: draft.text.trim() }]
      : [];
  });
  const keep = (next: CandidateReport) => queryClient.setQueryData(reportKeys.candidate(id), next);
  const save = useMutation({
    mutationFn: () => saveCandidateReport(id, drafts),
    onSuccess: (next) => {
      keep(next);
      setDrafts(draftsOf(next));
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  // The edits are saved before the question is asked, so what it shows, and any advice about the
  // new words, is the server's own answer.
  const ask = useMutation({
    mutationFn: async () => (changed ? saveCandidateReport(id, drafts) : report),
    onSuccess: (next) => {
      keep(next);
      setDrafts(draftsOf(next));
      setConfirming(true);
    },
    onError: problems.show,
  });
  const approve = useMutation({
    mutationFn: () => approveCandidateReport(id),
    onSuccess: (next) => {
      keep(next);
      setConfirming(false);
      toast.success(t("sharedToast"), {});
    },
    onError: (error) => {
      setConfirming(false);
      problems.show(error);
    },
  });
  const pending = save.isPending || ask.isPending || approve.isPending;
  const advice = report.items.filter(
    (item) => item.allowed && item.include && (item.warnings ?? []).length > 0,
  );

  return (
    <div className="grid items-start gap-4 xl:grid-cols-2">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
          <CardTitle>{t("title")}</CardTitle>
          <Badge tone={TONES[report.status]}>{t(`status.${report.status}`)}</Badge>
        </CardHeader>
        <CardContent className="grid gap-5">
          <p className="text-muted-foreground text-sm">{t("intro", { name })}</p>
          {report.status === "withdrawn" ? (
            <p className="rounded-xl bg-warning-subtle px-4 py-3 text-sm">
              {t("withdrawnBecause", { reason: report.withdrawn_reason ?? "" })}
            </p>
          ) : null}
          {report.items.map((item) => (
            <Item
              key={item.key}
              item={item}
              draft={drafts[item.key] ?? { text: "", include: false }}
              disabled={!canRelease}
              onChange={(draft) => setDrafts((now) => ({ ...now, [item.key]: draft }))}
            />
          ))}
          {canRelease ? null : <p className="text-muted-foreground text-xs">{t("readOnly")}</p>}
        </CardContent>
      </Card>
      <Card className="xl:sticky xl:top-20">
        <CardHeader>
          <CardTitle>{t("preview")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          {preview.length > 0 ? (
            <WhatTheySee items={preview} />
          ) : (
            <p className="text-muted-foreground text-sm">{t("previewEmpty")}</p>
          )}
          {canRelease ? (
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                variant="secondary"
                disabled={!changed || pending}
                onClick={() => save.mutate()}
              >
                {t("save")}
              </Button>
              <Button disabled={preview.length === 0 || pending} onClick={() => ask.mutate()}>
                {t("share")}
              </Button>
            </div>
          ) : null}
        </CardContent>
      </Card>
      {confirming ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setConfirming(false))}>
          <DialogContent
            title={t("confirmTitle", { name })}
            description={t("confirmHint")}
            closeLabel={t("cancel")}
          >
            <div className="max-h-80 overflow-y-auto rounded-lg border border-border p-4">
              <WhatTheySee items={report.preview ?? []} />
            </div>
            {advice.map((item) => (
              <Warnings key={item.key} name={nameOf(item)} warnings={item.warnings ?? []} />
            ))}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConfirming(false)}>
                {t("cancel")}
              </Button>
              <Button disabled={approve.isPending} onClick={() => approve.mutate()}>
                {t("confirm")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}

function Item({
  item,
  draft,
  disabled,
  onChange,
}: {
  item: CandidateReportItem;
  draft: { text: string; include: boolean };
  disabled: boolean;
  onChange: (draft: { text: string; include: boolean }) => void;
}) {
  const t = useTranslations("evaluation.feedback");
  const id = useId();
  const nameOf = useItemName();
  const label = nameOf(item);
  const on = item.allowed && draft.include;
  // The advice is about the saved words; new words are looked at when they're saved.
  const warnings = draft.text === item.text ? (item.warnings ?? []) : [];
  return (
    <div className="grid gap-2 border-separator border-t pt-4 first-of-type:border-t-0 first-of-type:pt-0">
      <div className="flex items-start gap-3">
        <Switch
          id={`${id}-on`}
          checked={on}
          disabled={disabled || !item.allowed}
          aria-describedby={item.allowed ? undefined : `${id}-not-allowed`}
          onCheckedChange={(include) => onChange({ ...draft, include })}
          className="mt-0.5"
        />
        <div className="grid gap-0.5">
          <Label htmlFor={`${id}-on`}>{label}</Label>
          {item.allowed ? null : (
            <p id={`${id}-not-allowed`} className="text-muted-foreground text-xs">
              {t("notAllowed")}
            </p>
          )}
        </div>
      </div>
      {on ? (
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-text`} className="sr-only">
            {t("text", { item: label })}
          </Label>
          <Textarea
            id={`${id}-text`}
            rows={4}
            maxLength={FEEDBACK_LENGTH}
            value={draft.text}
            disabled={disabled}
            aria-describedby={warnings.length > 0 ? `${id}-warnings` : undefined}
            onChange={(event) => onChange({ ...draft, text: event.target.value })}
          />
          <div id={`${id}-warnings`}>
            <Warnings warnings={warnings} />
          </div>
          {!disabled && item.suggested && item.suggested !== draft.text ? (
            <div>
              <Button
                size="sm"
                variant="ghost"
                aria-label={t("useSuggestedFor", { item: label })}
                onClick={() => onChange({ ...draft, text: item.suggested ?? "" })}
              >
                {t("useSuggested")}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/** What to look at again before a candidate reads a part. Advice, never a refusal. */
function Warnings({ warnings, name }: { warnings: readonly FeedbackWarning[]; name?: string }) {
  const t = useTranslations("evaluation.feedback");
  if (warnings.length === 0) return null;
  return (
    <ul className="grid gap-1">
      {warnings.map((warning) => (
        <li key={warning} className="flex items-start gap-2 text-sm">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
          <span>
            {name ? `${name}: ` : null}
            {t(`warnings.${warning}`)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** The feedback as the candidate's page shows it: the titles and the words, nothing else. */
function WhatTheySee({
  items,
}: {
  items: readonly { key: string; title: string; text: string }[];
}) {
  return (
    <dl className="grid gap-4">
      {items.map((item) => (
        <div key={item.key} className="grid gap-0.5">
          <dt className="font-medium text-sm">{item.title}</dt>
          <dd className="whitespace-pre-wrap break-words text-sm">{item.text}</dd>
        </div>
      ))}
    </dl>
  );
}

function Shared({
  id,
  name,
  report,
  canRelease,
}: {
  id: string;
  name: string;
  report: CandidateReport;
  canRelease: boolean;
}) {
  const t = useTranslations("evaluation.feedback");
  const format = useFormatter();
  const [withdrawing, setWithdrawing] = useState(false);
  return (
    <Card className="max-w-3xl">
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>{t("sharedTitle", { name })}</CardTitle>
        <Badge tone="success">{t("status.released")}</Badge>
      </CardHeader>
      <CardContent className="grid gap-5">
        {report.approved_at ? (
          <p className="text-muted-foreground text-sm">
            {t("sharedBy", {
              name: report.approved_by_name ?? t("someone"),
              when: format.dateTime(new Date(report.approved_at), {
                dateStyle: "medium",
                timeStyle: "short",
              }),
            })}
          </p>
        ) : null}
        <WhatTheySee items={report.released} />
        {canRelease ? (
          <div>
            <Button variant="secondary" onClick={() => setWithdrawing(true)}>
              {t("withdraw")}
            </Button>
          </div>
        ) : null}
      </CardContent>
      {withdrawing ? <WithdrawDialog id={id} onClose={() => setWithdrawing(false)} /> : null}
    </Card>
  );
}

function WithdrawDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const t = useTranslations("evaluation.feedback");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const field = useId();
  const [reason, setReason] = useState("");
  const withdraw = useMutation({
    mutationFn: () => withdrawCandidateReport(id, reason.trim()),
    onSuccess: (next) => {
      onClose();
      queryClient.setQueryData(reportKeys.candidate(id), next);
      toast.success(t("withdrawnToast"), {});
    },
    onError: problems.show,
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (reason.trim()) withdraw.mutate();
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("withdrawTitle")}
        description={t("withdrawHint")}
        closeLabel={t("cancel")}
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={field}>{t("reason")}</Label>
            <Textarea
              id={field}
              rows={3}
              maxLength={1000}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button
              type="submit"
              variant="danger"
              disabled={withdraw.isPending || reason.trim() === ""}
            >
              {t("withdrawConfirm")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
