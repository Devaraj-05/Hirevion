"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Badge, Button, cn, Dialog, DialogContent, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useId, useState } from "react";
import { saveBlob } from "@/admin/audit/api";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import {
  closeProblemReport,
  type Diagnostics,
  getDiagnostics,
  getDiagnosticsFile,
  getProblemLog,
  type ProblemReport,
  supportKeys,
  type TechnicalEntry,
} from "./api";

/** What went wrong is marked; the rest is there to be read in order. */
const TROUBLE = new Set([
  "interview.interrupted",
  "interview.abandoned",
  "interview.no_sound",
  "interview.question_no_sound",
  "checks.failed",
  "app.altered",
  "app.outdated",
  "app.unanswered",
  "app.unknown_build",
  "agent.awaited",
  "recording.stalled",
  "recording.failed",
  "recording.gap",
  "phone.disconnected",
  "ai.failed",
  "report.sent",
]);

/**
 * One interview's technical history (ADR-0174): what its equipment, its connection and our
 * services did, and the problems the candidate reported. It says nothing about their answers.
 */
export function TechnicalDialog({
  interviewId,
  onClose,
}: {
  interviewId: string;
  onClose: () => void;
}) {
  const t = useTranslations("technical");
  const found = useQuery({
    queryKey: supportKeys.diagnostics(interviewId),
    queryFn: () => getDiagnostics(interviewId),
    staleTime: 0,
  });
  const missing = isApiProblem(found.error) && found.error.status === 404;
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={found.data ? t("title", { reference: found.data.reference }) : t("titleUnknown")}
        closeLabel={t("close")}
        className="w-[min(46rem,calc(100vw-2rem))]"
      >
        {found.data ? (
          <Details found={found.data} />
        ) : found.isPending ? (
          <Skeleton className="h-64 w-full" />
        ) : missing ? (
          <p className="text-sm">{t("missing")}</p>
        ) : (
          <QueryFailed onRetry={() => void found.refetch()} />
        )}
      </DialogContent>
    </Dialog>
  );
}

function Details({ found }: { found: Diagnostics }) {
  const t = useTranslations("technical");
  const problems = useAdminProblem();
  const save = useMutation({
    mutationFn: () => getDiagnosticsFile(found.interview_id),
    onSuccess: (file) => saveBlob(file, `${found.reference}-technical.json`),
    onError: problems.show,
  });
  const facts: [string, ReactNode][] = [
    [t("facts.computer"), found.os ?? t("unknown")],
    [
      t("facts.app"),
      [found.client ? t(`clients.${found.client}`) : null, found.app_version]
        .filter(Boolean)
        .join(" · ") || t("unknown"),
    ],
    [t("facts.interruptions"), found.interruptions],
    [t("facts.reconnects"), found.reconnects],
  ];
  return (
    <div className="grid gap-6 text-sm">
      <p className="text-muted-foreground">{t("intro")}</p>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
        {facts.map(([name, value]) => (
          <div key={name} className="grid content-start gap-0.5">
            <dt className="text-muted-foreground text-xs">{name}</dt>
            <dd className="break-words font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {found.reports.length > 0 ? (
        <Part title={t("reports.title")}>
          <ul className="grid gap-4">
            {found.reports.map((report) => (
              <Report key={report.id} report={report} interviewId={found.interview_id} />
            ))}
          </ul>
        </Part>
      ) : null}
      <Recordings found={found} />
      <Services found={found} />
      <Part title={t("history.title")}>
        {found.history.length > 0 ? (
          <ol className="grid gap-2">
            {found.history.map((entry, index) => (
              // Two things may happen at the same moment: their place tells them apart.
              // biome-ignore lint/suspicious/noArrayIndexKey: the list never changes its order.
              <Happened key={`${entry.at}-${index}`} entry={entry} />
            ))}
          </ol>
        ) : (
          <p className="text-muted-foreground">{t("history.empty")}</p>
        )}
        {found.shortened ? (
          <p className="text-muted-foreground text-xs">{t("history.shortened")}</p>
        ) : null}
      </Part>
      <div className="flex flex-wrap items-center justify-between gap-3 border-separator border-t pt-4">
        <p className="max-w-[26rem] text-muted-foreground text-xs">{t("file.hint")}</p>
        <Button variant="secondary" disabled={save.isPending} onClick={() => save.mutate()}>
          {t("file.save")}
        </Button>
      </div>
    </div>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="grid gap-3">
      <h3 id={id} className="font-semibold">
        {title}
      </h3>
      {children}
    </section>
  );
}

function Report({ report, interviewId }: { report: ProblemReport; interviewId: string }) {
  const t = useTranslations("technical.reports");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [log, setLog] = useState<string | null>(null);
  const time = (at: string) =>
    format.dateTime(new Date(at), { dateStyle: "medium", timeStyle: "short" });
  const read = useMutation({
    mutationFn: () => getProblemLog(report.id),
    onSuccess: setLog,
    onError: problems.show,
  });
  const close = useMutation({
    mutationFn: () => closeProblemReport(report.id),
    onSuccess: () => {
      toast.success(t("solvedToast"), {});
      return queryClient.invalidateQueries({ queryKey: supportKeys.diagnostics(interviewId) });
    },
    onError: problems.show,
  });
  return (
    <li className="grid gap-2 rounded-md border border-separator p-4">
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium">{report.reference}</span>
        <time dateTime={report.sent_at} className="text-muted-foreground">
          {time(report.sent_at)}
        </time>
        {report.closed_at ? <Badge tone="success">{t("solved")}</Badge> : null}
      </p>
      <p className={cn("whitespace-pre-wrap break-words", report.note || "text-muted-foreground")}>
        {report.note || t("noNote")}
      </p>
      {log === null ? null : (
        // Focusable, so that the keyboard can scroll it.
        <pre
          // biome-ignore lint/a11y/noNoninteractiveTabindex: a part that scrolls must be reachable.
          tabIndex={0}
          role="log"
          aria-label={t("logOf", { reference: report.reference })}
          className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md bg-muted p-3 font-mono text-xs"
        >
          {report.shortened ? `${t("shortened")}\n` : null}
          {log}
        </pre>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {log === null && report.log_characters > 0 ? (
          <Button
            size="sm"
            variant="secondary"
            disabled={read.isPending}
            onClick={() => read.mutate()}
          >
            {t("showLog")}
          </Button>
        ) : null}
        {report.closed_at ? null : (
          <Button size="sm" disabled={close.isPending} onClick={() => close.mutate()}>
            {t("solve")}
          </Button>
        )}
        <p className="ml-auto text-muted-foreground text-xs">
          {report.closed_at && report.closed_by
            ? t("solvedBy", { name: report.closed_by, time: time(report.closed_at) })
            : t("kept", {
                time: format.dateTime(new Date(report.kept_until), { dateStyle: "medium" }),
              })}
        </p>
      </div>
    </li>
  );
}

function Recordings({ found }: { found: Diagnostics }) {
  const t = useTranslations("technical.recordings");
  const track = useTrack();
  if (found.tracks.length === 0) return null;
  return (
    <Part title={t("title")}>
      <ul className="grid gap-1.5">
        {found.tracks.map((one) => (
          <li key={one.track} className="flex flex-wrap gap-x-3">
            <span className="min-w-36 font-medium">{track(one.track)}</span>
            <span className="text-muted-foreground">
              {[
                t("arrived", { count: one.arrived }),
                one.waiting > 0 ? t("waiting", { count: one.waiting }) : null,
                one.gaps > 0 ? t("gaps", { count: one.gaps }) : null,
                one.most_attempts > 1 ? t("attempts", { count: one.most_attempts }) : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </li>
        ))}
      </ul>
    </Part>
  );
}

function Services({ found }: { found: Diagnostics }) {
  const t = useTranslations("technical.services");
  const format = useFormatter();
  if (found.ai.length === 0) return null;
  const seconds = (ms: number) =>
    format.number(ms / 1000, {
      maximumFractionDigits: 1,
      style: "unit",
      unit: "second",
      unitDisplay: "long",
    });
  const calls = found.ai.reduce((sum, one) => sum + one.calls, 0);
  const failed = found.ai.reduce((sum, one) => sum + one.failed, 0);
  const slowest = Math.max(...found.ai.map((one) => one.slowest_ms));
  return (
    <Part title={t("title")}>
      <p>{t("summary", { calls, failed, slowest: seconds(slowest) })}</p>
    </Part>
  );
}

function useTrack() {
  const t = useTranslations("technical.tracks");
  return (track: string) => {
    const [, kind = track, number = ""] = /^(.*?)(?:-(\d+))?$/.exec(track) ?? [];
    return t.has(kind as "screen")
      ? t(kind as "screen", { number: number === "1" ? "" : number }).trim()
      : track;
  };
}

function Happened({ entry }: { entry: TechnicalEntry }) {
  const t = useTranslations("technical.history");
  const format = useFormatter();
  const track = useTrack();
  const key = `${entry.area}.${entry.what}`;
  const { details } = entry;
  const words = (value: unknown) =>
    (Array.isArray(value) ? value : [value])
      .filter((one) => one !== null && one !== undefined && one !== "")
      .map((one) => String(one).replaceAll("_", " "))
      .join(", ");
  const more = [
    typeof details.track === "string" ? track(details.track) : "",
    words(details.failed),
    words(details.warned),
    words(details.reasons),
    words(details.reason),
    words(details.error),
    words(details.version),
    typeof details.seconds === "number" ? t("seconds", { count: details.seconds }) : "",
    typeof details.number === "number" ? t("reportNumber", { number: details.number }) : "",
  ].filter(Boolean);
  const time = (at: string) => format.dateTime(new Date(at), { timeStyle: "medium" });
  return (
    <li className="grid gap-x-4 gap-y-0.5 sm:grid-cols-[11rem_minmax(0,1fr)]">
      <span className="text-muted-foreground tabular-nums">
        <time dateTime={entry.at}>
          {format.dateTime(new Date(entry.at), { dateStyle: "short", timeStyle: "medium" })}
        </time>
        {entry.until ? ` – ${time(entry.until)}` : null}
      </span>
      <span className="break-words">
        <span className={cn(TROUBLE.has(key) && "font-medium text-danger")}>
          {t.has(`says.${key}` as "says.interview.started")
            ? t(`says.${key}` as "says.interview.started")
            : words(`${entry.area}: ${entry.what}`)}
        </span>
        {more.length > 0 ? (
          <span className="text-muted-foreground">{` · ${more.join(" · ")}`}</span>
        ) : null}
      </span>
    </li>
  );
}
