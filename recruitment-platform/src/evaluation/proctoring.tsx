"use client";

import { Badge, type BadgeTone, Button, cn, Dialog, DialogContent, Skeleton } from "@hirevion/ui";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CirclePlay, ImageOff } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useEffect, useId, useState } from "react";
import {
  type EvidenceItem,
  getEvidence,
  type ProctorEvent,
  proctoringKeys,
} from "@/interviews/proctoring-api";
import { type AppCheckOutcome, getProctoringEvents, reviewKeys } from "@/review/api";
import { EventsPanel } from "@/review/panels";
import { kindOf } from "@/review/review-model";
import { clock, eventOffset } from "@/review/sync";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { APP_RECORDS, type ApplicationRow, evaluationPageKeys, getApplications } from "./api";
import { BrowserSession } from "./browser-session";
import { useDuration } from "./score";

const DASH = "—";
/** The evidence links last five minutes (the API's signing); the list is reused for four, and a
 * picture failing in the last half minute or after is taken as an expired link. */
const LINK_LIFETIME_MS = 5 * 60_000;
const LINK_REUSE_MS = 4 * 60_000;
const LINK_MARGIN_MS = 30_000;
/** A look-away's row, always in this order (C8-20, owner 2026-12-05): what was on the screen,
 * the candidate, the room. */
const SLOTS = ["screen", "camera", "third_eye"] as const;
type Slot = (typeof SLOTS)[number];
const DIRECTIONS = ["left", "right", "up", "down"] as const;
/** The desktop reports a blocked app once per process, so one app shows up as many alerts at
 * the same moment: alerts of one kind for one app this close together share a row. */
const SAME_MOMENT_MS = 60_000;
const LOOK_AWAY = "GAZE_DEVIATION";

/**
 * The Proctoring tab (C8-27): the candidate's background apps, the footage of each look-away and
 * other critical moment, and the events a reviewer confirms or dismisses. Times are the
 * interview's own clock, from `anchor` (when the candidate started); each one opens the
 * conversation there.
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
      <Computer id={id} anchor={anchor} onJump={onJump} />
      <Footage id={id} anchor={anchor} onJump={onJump} />
      <EventsPanel
        id={id}
        anchor={anchor}
        canReview={canReview}
        onJump={onJump}
        hidden={APP_RECORDS}
      />
    </div>
  );
}

/** What is known of the candidate's computer: the app and the programs beside it, or, for an
 * interview in a browser (ADR-0164), that nobody could look. */
function Computer(props: { id: string; anchor: string | null; onJump: (ms: number) => void }) {
  const browser = useAllEvents(props.id).data?.pages[0]?.browser;
  if (browser) return <BrowserSession notChecked={browser.not_checked} />;
  return (
    <>
      <AppCheck id={props.id} />
      <Applications {...props} />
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

/** A moment in the interview as a button that plays the conversation from there; without the
 * interview's start it is the time of day, as text. */
function Moment({
  at,
  label,
  anchor,
  onJump,
}: {
  at: string;
  label: (time: string) => string;
  anchor: string | null;
  onJump: (ms: number) => void;
}) {
  const format = useFormatter();
  const offset = eventOffset(anchor, at);
  if (offset === null) {
    return (
      <span className="tabular-nums">{format.dateTime(new Date(at), { timeStyle: "short" })}</span>
    );
  }
  const ms = Math.max(0, offset);
  return (
    <button
      type="button"
      onClick={() => onJump(ms)}
      aria-label={label(clock(ms))}
      className="inline-flex min-h-7 items-center gap-1 rounded-full bg-accent-subtle px-2.5 font-medium text-accent-subtle-foreground text-xs tabular-nums transition-colors hover:bg-accent-subtle/70"
    >
      <CirclePlay aria-hidden className="size-3.5" />
      {clock(ms)}
    </button>
  );
}

function SectionHeading({
  id,
  title,
  children,
}: {
  id: string;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="mb-3 grid gap-1">
      <h3 id={id} className="font-semibold text-[1.0625rem] tracking-tight">
        {title}
      </h3>
      {children}
    </div>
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
            <Moment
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
          <Moment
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

  const all = apps.data?.applications ?? [];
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
        <div className="grid gap-6">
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
 * Windows' own processes are left out by the server. */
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
  const heading = useId();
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
        </div>
      ),
    },
    {
      id: "started",
      header: t("started"),
      className: "whitespace-nowrap",
      cell: (row) =>
        row.opened_at ? (
          <Moment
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
          <Moment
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
  return (
    <section aria-labelledby={heading} className="grid gap-3">
      <div className="grid gap-1">
        <h4 id={heading} className="font-semibold text-[0.9375rem] tracking-tight">
          {t("title")}
        </h4>
        <p className="max-w-3xl text-muted-foreground text-sm">{t("lead")}</p>
      </div>
      <GroupedTable
        caption={t("title")}
        columns={columns}
        rows={rows}
        getRowId={getRowId}
        loading={loading}
        empty={<p className="text-center text-muted-foreground text-sm">{t("empty")}</p>}
      />
    </section>
  );
}

interface Picture {
  item: EvidenceItem;
  url: string;
  slot: Slot | "other";
}

interface Row {
  key: string;
  event: ProctorEvent | undefined;
  /** The alerts the row stands for: more than one when an app's repeated alerts were folded. */
  count: number;
  pictures: Picture[];
}

/** The app an alert names (a blocked process's name), when it names one. */
function appOf(event: ProctorEvent | undefined): string | null {
  const name = event?.details?.name;
  return typeof name === "string" && name ? name : null;
}

/** Whether a later alert repeats a row's: the same kind, the same app, the same moment. */
function repeats(row: Row, event: ProctorEvent): boolean {
  const app = appOf(event);
  return (
    app !== null &&
    event.event !== LOOK_AWAY &&
    row.event?.event === event.event &&
    appOf(row.event) === app &&
    Math.abs(Date.parse(event.started_at) - Date.parse(row.event.started_at)) <= SAME_MOMENT_MS
  );
}

function slotOf(item: EvidenceItem, event: ProctorEvent | undefined): Slot | "other" {
  const capture = item.ref?.capture;
  if (capture === "screen" || capture === "camera" || capture === "third_eye") return capture;
  return event?.source === "third_eye" ? "third_eye" : "other";
}

/** Every proctoring event, every page of them: a picture's row needs its event. */
function useAllEvents(id: string) {
  const events = useInfiniteQuery({
    queryKey: reviewKeys.events(id),
    queryFn: ({ pageParam }) => getProctoringEvents(id, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = events;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);
  return events;
}

/**
 * The footage (owner, 2026-12-05): one row for each look-away and each other moment the desktop
 * or the phone took pictures at, with the screen, the main camera and the side camera side by
 * side, and "Not captured" where a source sent nothing. Opening the tab is the audited look, so
 * the pictures load at once, from five-minute links.
 */
function Footage({
  id,
  anchor,
  onJump,
}: {
  id: string;
  anchor: string | null;
  onJump: (ms: number) => void;
}) {
  const t = useTranslations("evaluation.footage");
  const names = useTranslations("interviews.proctoring.events");
  const duration = useDuration();
  const heading = useId();
  const [enlarged, setEnlarged] = useState<number | null>(null);
  // Pictures that failed, by link: fresh links from a reload are tried again.
  const [failed, setFailed] = useState<ReadonlySet<string>>(new Set());
  const [expired, setExpired] = useState<ReadonlySet<string>>(new Set());
  const events = useAllEvents(id);
  const evidence = useQuery({
    queryKey: proctoringKeys.evidence(id),
    queryFn: () => getEvidence(id),
    staleTime: LINK_REUSE_MS,
    // Each load is an audited look: only the recruiter's own clicks load it again.
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });

  const byId = new Map(
    (events.data?.pages.flatMap((page) => page.events) ?? []).map((event) => [event.id, event]),
  );
  const nameOf = (event: ProctorEvent | undefined): string => {
    if (!event) return t("looked.away");
    if (event.event === "GAZE_DEVIATION") {
      const direction = DIRECTIONS.find((one) => one === event.details?.direction);
      return t(`looked.${direction ?? "away"}`);
    }
    const kind = kindOf(event);
    return names.has(kind as "FACE_ABSENT") ? names(kind as "FACE_ABSENT") : kind;
  };
  const offsetOf = (event: ProctorEvent | undefined) =>
    event ? eventOffset(anchor, event.started_at) : null;
  const timeOf = (event: ProctorEvent | undefined) => {
    const offset = offsetOf(event);
    return offset === null ? DASH : clock(Math.max(0, offset));
  };

  // Every look-away has a row, pictures or not; any other moment has one when it has pictures.
  const found: Row[] = [...byId.values()]
    .filter((event) => event.event === LOOK_AWAY)
    .map((event) => ({ key: event.id, event, count: 1, pictures: [] }));
  for (const item of evidence.data?.items ?? []) {
    if (!item.url || !item.content_type?.startsWith("image/")) continue;
    const key = item.event_id ?? item.id;
    const event = item.event_id ? byId.get(item.event_id) : undefined;
    const picture: Picture = { item, url: item.url, slot: slotOf(item, event) };
    const row = found.find((one) => one.key === key);
    if (row) row.pictures.push(picture);
    else found.push({ key, event, count: 1, pictures: [picture] });
  }
  // In the interview's order; pictures without a known moment go last.
  const when = (row: Row) => offsetOf(row.event) ?? Number.MAX_SAFE_INTEGER;
  found.sort((a, b) => when(a) - when(b));
  // One app's repeated alerts share the first one's row: its pictures, then any source it
  // lacks from the others.
  const rows: Row[] = [];
  for (const row of found) {
    const into = row.event ? rows.find((one) => repeats(one, row.event as ProctorEvent)) : null;
    if (!into) {
      rows.push({ ...row, pictures: [...row.pictures] });
      continue;
    }
    into.count += 1;
    const has = new Set(into.pictures.map((picture) => picture.slot));
    into.pictures.push(...row.pictures.filter((picture) => !has.has(picture.slot)));
  }
  // Each row's tiles: the three sources in order, then anything else it has.
  const tiles = rows.map((row) => {
    const placed = SLOTS.map((slot) => ({
      slot,
      picture: row.pictures.find((picture) => picture.slot === slot),
    }));
    const used = new Set(placed.flatMap((tile) => (tile.picture ? [tile.picture.item.id] : [])));
    const extra = row.pictures
      .filter((picture) => !used.has(picture.item.id))
      .map((picture) => ({ slot: picture.slot, picture }));
    return [...placed, ...extra];
  });
  const shown = tiles.flatMap((row, index) =>
    row.flatMap((tile) =>
      tile.picture ? [{ picture: tile.picture, row: rows[index] as Row }] : [],
    ),
  );
  const open = enlarged === null ? null : (shown[enlarged] ?? null);
  const untaken = (evidence.data?.items ?? []).filter(
    (item) => item.origin === "server" && !item.url && item.ref?.status === "requested",
  ).length;
  const anyExpired = shown.some(({ picture }) => expired.has(picture.url));
  const onError = (url: string) => {
    const late = Date.now() - evidence.dataUpdatedAt >= LINK_LIFETIME_MS - LINK_MARGIN_MS;
    (late ? setExpired : setFailed)((now) => new Set(now).add(url));
  };
  const sourceName = (slot: Slot | "other") => t(`sources.${slot}`);

  return (
    <section aria-labelledby={heading}>
      <SectionHeading id={heading} title={t("title")}>
        <p className="max-w-3xl text-muted-foreground text-sm">{t("lead")}</p>
        <p className="text-muted-foreground text-xs">{t("privacy")}</p>
        {untaken > 0 ? (
          <p className="text-muted-foreground text-xs">{t("untaken", { count: untaken })}</p>
        ) : null}
      </SectionHeading>
      {anyExpired ? (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-surface-muted px-4 py-2.5">
          <p className="text-sm">{t("expiredLead")}</p>
          <Button
            size="sm"
            variant="secondary"
            disabled={evidence.isFetching}
            onClick={() => {
              setExpired(new Set());
              void evidence.refetch();
            }}
          >
            {t("reload")}
          </Button>
        </div>
      ) : null}
      {evidence.isPending || events.isPending ? (
        <Skeleton className="h-48 w-full rounded-2xl" />
      ) : evidence.isError ? (
        <p className="surface-card px-5 py-4 text-muted-foreground text-sm">{t("loadFailed")}</p>
      ) : rows.length === 0 ? (
        <p className="surface-card px-5 py-4 text-muted-foreground text-sm">{t("empty")}</p>
      ) : (
        <ol aria-labelledby={heading} className="grid gap-3">
          {rows.map((row, index) => {
            const name = nameOf(row.event);
            const app = appOf(row.event);
            const time = timeOf(row.event);
            const lasted = row.event?.duration_ms;
            return (
              <li key={row.key} className="surface-card grid gap-3 p-4">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
                  {row.event ? (
                    <Moment
                      at={row.event.started_at}
                      anchor={anchor}
                      onJump={onJump}
                      label={(at) => t("jump", { time: at, name })}
                    />
                  ) : null}
                  <span className="font-medium">{name}</span>
                  {app ? <span className="break-all">{app}</span> : null}
                  {row.count > 1 ? (
                    <span className="text-muted-foreground tabular-nums">
                      {t("alerts", { count: row.count })}
                    </span>
                  ) : null}
                  {lasted ? (
                    <span className="text-muted-foreground tabular-nums">{duration(lasted)}</span>
                  ) : null}
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {(tiles[index] ?? []).map(({ slot, picture }) => {
                    const source = sourceName(slot);
                    const problem = !picture
                      ? null
                      : expired.has(picture.url)
                        ? "expired"
                        : failed.has(picture.url)
                          ? "notLoaded"
                          : null;
                    return (
                      <figure
                        key={picture ? picture.item.id : `${row.key}:${slot}`}
                        className="grid content-start gap-1.5"
                      >
                        {!picture || problem ? (
                          <div
                            className={cn(
                              "grid place-items-center gap-1 rounded-xl bg-surface-muted px-3 text-center text-muted-foreground text-sm",
                              // A row with no picture at all stays short; one with some keeps
                              // its tiles the pictures' shape.
                              row.pictures.length === 0 ? "min-h-20 py-3" : "aspect-video",
                            )}
                          >
                            <span className="grid justify-items-center gap-1.5">
                              <ImageOff aria-hidden className="size-5 opacity-60" />
                              {problem ? t(problem) : t("notCaptured")}
                            </span>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() =>
                              setEnlarged(
                                shown.findIndex((one) => one.picture.item.id === picture.item.id),
                              )
                            }
                            aria-label={t("enlarge", { source, time })}
                            className="block w-full cursor-zoom-in overflow-hidden rounded-xl outline-offset-2 focus-visible:outline-2 focus-visible:outline-ring"
                          >
                            {/* biome-ignore lint/performance/noImgElement: a five-minute signed link to private storage, not an asset Next.js could optimise */}
                            <img
                              key={picture.url}
                              src={picture.url}
                              alt={t("alt", { source, time, name })}
                              loading="lazy"
                              onError={() => onError(picture.url)}
                              className="aspect-video w-full bg-surface-muted object-contain"
                            />
                          </button>
                        )}
                        <figcaption className="px-1 text-muted-foreground text-xs">
                          {source}
                        </figcaption>
                      </figure>
                    );
                  })}
                </div>
              </li>
            );
          })}
        </ol>
      )}
      {open && enlarged !== null ? (
        <Dialog open onOpenChange={(next) => (next ? undefined : setEnlarged(null))}>
          <DialogContent
            title={
              appOf(open.row.event)
                ? t("withApp", { name: nameOf(open.row.event), app: appOf(open.row.event) ?? "" })
                : nameOf(open.row.event)
            }
            description={t("caption", {
              source: sourceName(open.picture.slot),
              time: timeOf(open.row.event),
            })}
            closeLabel={t("close")}
            className="w-[min(64rem,calc(100vw-2rem))]"
            footer={
              <>
                <Button asChild size="sm" variant="ghost">
                  <a href={open.picture.url} target="_blank" rel="noreferrer">
                    {t("openNewTab")}
                  </a>
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={enlarged === 0}
                  onClick={() => setEnlarged(enlarged - 1)}
                >
                  {t("previous")}
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={enlarged >= shown.length - 1}
                  onClick={() => setEnlarged(enlarged + 1)}
                >
                  {t("next")}
                </Button>
              </>
            }
          >
            {/* biome-ignore lint/performance/noImgElement: a five-minute signed link to private storage, not an asset Next.js could optimise */}
            <img
              src={open.picture.url}
              alt={t("alt", {
                source: sourceName(open.picture.slot),
                time: timeOf(open.row.event),
                name: nameOf(open.row.event),
              })}
              className="max-h-[70vh] w-full rounded-xl bg-surface-muted object-contain"
            />
            <p className="text-muted-foreground text-xs tabular-nums">
              {t("position", { index: enlarged + 1, total: shown.length })}
            </p>
          </DialogContent>
        </Dialog>
      ) : null}
    </section>
  );
}
