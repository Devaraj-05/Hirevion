"use client";

import { Badge, type BadgeTone, cn, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import type { AppCheckOutcome } from "@/review/api";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { APP_RECORDS, type ApplicationRow, evaluationPageKeys, getApplications } from "./api";
import { BrowserSession } from "./browser-session";
import { ProctoringEvents } from "./events";
import { LINK_REUSE_MS, MomentButton, SectionHeading, useAllEvents } from "./proctoring-parts";
import { useDuration } from "./score";

const DASH = "—";
/**
 * The Proctoring tab (C8-27), in the order a reviewer needs it (C9-12, ADR-0172): what was
 * noticed, the worst first and with its footage; then the candidate's apps; then whether the
 * interview app was ours. Times are the interview's own clock, from `anchor` (when the candidate
 * started); each one opens the conversation there.
 */
export function ProctoringTab({
  id,
  anchor,
  canReview,
  onJump,
}: {
  id: string;
  anchor: string | null;
  canReview: boolean;
  onJump: (ms: number) => void;
}) {
  return (
    <div className="grid gap-6">
      <ProctoringEvents
        id={id}
        anchor={anchor}
        canReview={canReview}
        onJump={onJump}
        hidden={APP_RECORDS}
      />
      <Computer id={id} anchor={anchor} onJump={onJump} />
    </div>
  );
}

/** What is known of the candidate's computer: the programs and the app beside them, or, for an
 * interview in a browser (ADR-0164), that nobody could look. */
function Computer(props: { id: string; anchor: string | null; onJump: (ms: number) => void }) {
  const browser = useAllEvents(props.id).data?.pages[0]?.browser;
  if (browser) return <BrowserSession notChecked={browser.not_checked} />;
  return (
    <>
      <Applications {...props} />
      <AppCheck id={props.id} />
    </>
  );
}

const APP_TONES: Record<AppCheckOutcome, BadgeTone> = {
  verified: "success",
  outdated: "warning",
  unknown_build: "neutral",
  altered: "danger",
  unanswered: "warning",
};
const APP_NOTES = ["debugger", "webview_overrides", "signature_broken"] as const;
/** A PC's clock this far from ours is worth a word. */
const CLOCK_NOTE_SECONDS = 120;

/** Whether the interview app was the one we released, as far as a server can tell (ADR-0115). */
function AppCheck({ id }: { id: string }) {
  const t = useTranslations("evaluation.appCheck");
  const heading = useId();
  const report = useAllEvents(id).data?.pages[0];
  if (!report) return null;
  const check = report.app_check;
  const notes = check
    ? [
        ...APP_NOTES.filter((note) => check.reasons.includes(note)).map((note) =>
          t(`notes.${note}`),
        ),
        ...(check.changed ? [t("notes.changed")] : []),
        ...(Math.abs(check.clock_offset_seconds ?? 0) > CLOCK_NOTE_SECONDS
          ? [
              t((check.clock_offset_seconds ?? 0) > 0 ? "notes.clockAhead" : "notes.clockBehind", {
                minutes: Math.round(Math.abs(check.clock_offset_seconds ?? 0) / 60),
              }),
            ]
          : []),
      ]
    : [];
  return (
    <section aria-labelledby={heading}>
      <SectionHeading id={heading} title={t("title")}>
        <p className="text-muted-foreground text-sm">{t("lead")}</p>
      </SectionHeading>
      <div className="surface-card grid gap-2 p-4 text-sm">
        <p className="flex flex-wrap items-center gap-2">
          {check ? (
            <>
              <Badge tone={APP_TONES[check.outcome]}>{t(`short.${check.outcome}`)}</Badge>
              <span>{t(`outcomes.${check.outcome}`, { version: check.app_version ?? DASH })}</span>
              <span className="text-muted-foreground">{t("asked", { count: check.checks })}</span>
            </>
          ) : (
            <span className="text-muted-foreground">{t("never")}</span>
          )}
        </p>
        {notes.length > 0 ? (
          <ul className="list-disc pl-5 text-muted-foreground">
            {notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        ) : null}
      </div>
    </section>
  );
}

/** The apps the candidate had open (owner, 2026-12-06): when each opened and closed, for how
 * long, how often the candidate went to it, and which the policy blocks, in words as well as
 * red. No window title or path is ever shown. */
function Applications({
  id,
  anchor,
  onJump,
}: {
  id: string;
  anchor: string | null;
  onJump: (ms: number) => void;
}) {
  const t = useTranslations("evaluation.apps");
  const duration = useDuration();
  const heading = useId();
  const apps = useQuery({
    queryKey: evaluationPageKeys.applications(id),
    queryFn: () => getApplications(id),
    // Each load is an audited look.
    staleTime: LINK_REUSE_MS,
    refetchOnWindowFocus: false,
  });

  const columns: GroupedColumn<ApplicationRow>[] = [
    {
      id: "app",
      header: t("app"),
      cell: (row) => (
        <div className="grid min-w-44 gap-1">
          <span className="break-all font-medium">{row.name}</span>
          {row.publisher ? (
            <span className="text-muted-foreground text-xs">{row.publisher}</span>
          ) : null}
          {row.blocked ? (
            <span className="flex flex-wrap items-center gap-1.5">
              <Badge tone="danger">{t("blocked")}</Badge>
              {row.category_name || row.category ? (
                <span className="text-danger text-xs">{row.category_name ?? row.category}</span>
              ) : null}
            </span>
          ) : null}
        </div>
      ),
    },
    {
      id: "opened",
      header: t("opened"),
      className: "whitespace-nowrap",
      cell: (row) =>
        row.opened_at ? (
          <span className="grid justify-items-start gap-1">
            <MomentButton
              at={row.opened_at}
              anchor={anchor}
              onJump={onJump}
              label={(time) => t("jumpOpened", { time, name: row.name })}
            />
            {row.already_running ? (
              <span className="text-muted-foreground text-xs">{t("alreadyRunning")}</span>
            ) : null}
          </span>
        ) : row.already_running ? (
          <span className="text-muted-foreground">{t("alreadyRunning")}</span>
        ) : (
          DASH
        ),
    },
    {
      id: "closed",
      header: t("closed"),
      className: "whitespace-nowrap",
      cell: (row) =>
        row.closed_at ? (
          <MomentButton
            at={row.closed_at}
            anchor={anchor}
            onJump={onJump}
            label={(time) => t("jumpClosed", { time, name: row.name })}
          />
        ) : row.still_open ? (
          <Badge tone="info">{t("stillOpen")}</Badge>
        ) : (
          DASH
        ),
    },
    {
      id: "open",
      header: t("openFor"),
      className: "whitespace-nowrap tabular-nums",
      cell: (row) => (row.open_ms === null ? DASH : duration(row.open_ms)),
    },
    {
      id: "switches",
      header: t("switches"),
      className: "whitespace-nowrap tabular-nums",
      cell: (row) =>
        row.switches > 0 ? t("times", { count: row.switches, away: duration(row.away_ms) }) : DASH,
    },
  ];

  // What the policy blocks comes first; the rest stay in the order they opened.
  const all = [...(apps.data?.applications ?? [])].sort(
    (a, b) => Number(b.blocked) - Number(a.blocked),
  );
  const rowId = (row: ApplicationRow) =>
    `${row.name}:${row.opened_at ?? ""}:${row.closed_at ?? ""}`;
  return (
    <section aria-labelledby={heading}>
      <SectionHeading id={heading} title={t("title")}>
        <p className="max-w-3xl text-muted-foreground text-sm">{t("lead")}</p>
        {apps.data?.processes_at_start ? (
          <p className="text-muted-foreground text-xs">
            {t("atStart", { count: apps.data.processes_at_start })}
          </p>
        ) : null}
      </SectionHeading>
      {apps.isError ? (
        <p className="surface-card px-5 py-4 text-muted-foreground text-sm">{t("loadFailed")}</p>
      ) : (
        <div className="grid gap-3">
          <GroupedTable
            caption={t("windowed")}
            columns={columns}
            rows={all.filter((row) => !row.background)}
            getRowId={rowId}
            loading={apps.isPending}
            empty={<p className="text-center text-muted-foreground text-sm">{t("empty")}</p>}
          />
          <BackgroundApps
            rows={all.filter((row) => row.background)}
            loading={apps.isPending}
            anchor={anchor}
            onJump={onJump}
            getRowId={rowId}
          />
        </div>
      )}
    </section>
  );
}

/** The apps that ran without a window (C8-29, owner 2026-12-07: "record every background apps
 * that are running during the interview"): when each started and stopped, and for how long.
 * Windows' own processes are left out by the server. There can be dozens, so they are one line
 * until somebody opens it, or at once when the policy blocks one of them. */
function BackgroundApps({
  rows,
  loading,
  anchor,
  onJump,
  getRowId,
}: {
  rows: ApplicationRow[];
  loading: boolean;
  anchor: string | null;
  onJump: (ms: number) => void;
  getRowId: (row: ApplicationRow) => string;
}) {
  const t = useTranslations("evaluation.apps.background");
  const duration = useDuration();
  const list = useId();
  const [chosen, setChosen] = useState<boolean | null>(null);
  const columns: GroupedColumn<ApplicationRow>[] = [
    {
      id: "app",
      header: t("app"),
      cell: (row) => (
        <div className="grid min-w-44 gap-1">
          <span className="break-all font-medium">{row.name}</span>
          {row.publisher ? (
            <span className="text-muted-foreground text-xs">{row.publisher}</span>
          ) : null}
          {row.blocked ? (
            <span>
              <Badge tone="danger">{t("blocked")}</Badge>
            </span>
          ) : null}
        </div>
      ),
    },
    {
      id: "started",
      header: t("started"),
      className: "whitespace-nowrap",
      cell: (row) =>
        row.opened_at ? (
          <MomentButton
            at={row.opened_at}
            anchor={anchor}
            onJump={onJump}
            label={(time) => t("jumpStarted", { time, name: row.name })}
          />
        ) : row.already_running ? (
          <span className="text-muted-foreground">{t("alreadyRunning")}</span>
        ) : (
          DASH
        ),
    },
    {
      id: "stopped",
      header: t("stopped"),
      className: "whitespace-nowrap",
      cell: (row) =>
        row.closed_at ? (
          <MomentButton
            at={row.closed_at}
            anchor={anchor}
            onJump={onJump}
            label={(time) => t("jumpStopped", { time, name: row.name })}
          />
        ) : row.still_open ? (
          <Badge tone="info">{t("stillRunning")}</Badge>
        ) : (
          DASH
        ),
    },
    {
      id: "ran",
      header: t("ranFor"),
      className: "whitespace-nowrap tabular-nums",
      cell: (row) => (row.open_ms === null ? DASH : duration(row.open_ms)),
    },
  ];
  if (loading) return <Skeleton className="h-11 w-full rounded-2xl" />;
  if (rows.length === 0) {
    return <p className="surface-card px-4 py-3 text-muted-foreground text-sm">{t("empty")}</p>;
  }
  const blocked = rows.filter((row) => row.blocked).length;
  const open = chosen ?? blocked > 0;
  return (
    <div className="grid gap-3">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? list : undefined}
        onClick={() => setChosen(!open)}
        className="surface-card flex min-h-11 w-full items-center gap-2 px-4 py-2.5 text-left font-medium text-sm transition-colors hover:bg-surface-muted"
      >
        <ChevronRight
          aria-hidden
          className={cn(
            "size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none",
            open && "rotate-90",
          )}
        />
        {t("summary", { count: rows.length, blocked })}
      </button>
      {open ? (
        <div id={list} className="grid gap-3">
          <p className="max-w-3xl text-muted-foreground text-sm">{t("lead")}</p>
          <GroupedTable caption={t("title")} columns={columns} rows={rows} getRowId={getRowId} />
        </div>
      ) : null}
    </div>
  );
}
