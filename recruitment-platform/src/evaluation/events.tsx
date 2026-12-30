"use client";

import { Badge, Button, Dialog, DialogContent, SeverityBadge, Skeleton } from "@hirevion/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ImageOff } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { getEvidence, type ProctorEvent, proctoringKeys } from "@/interviews/proctoring-api";
import { reviewKeys } from "@/review/api";
import { kindOf } from "@/review/review-model";
import { clock, eventOffset } from "@/review/sync";
import { EventReview } from "./event-review";
import {
  appOf,
  groupMoments,
  LOOK_AWAY,
  type Moment,
  type MomentGroup,
  type Picture,
  type Slot,
  tilesOf,
} from "./moments-model";
import {
  LINK_LIFETIME_MS,
  LINK_REUSE_MS,
  MomentButton,
  SectionHeading,
  useAllEvents,
} from "./proctoring-parts";
import { useDuration } from "./score";

const DASH = "—";
/** A picture failing in the last half minute of its link, or after, is taken as an expired link. */
const LINK_MARGIN_MS = 30_000;
const DIRECTIONS = ["left", "right", "up", "down"] as const;
/** How many moments of one kind show before "Show more" (C8-21). */
const MOMENTS_SHOWN = 3;

/** What went wrong with a picture's link, if anything. */
type Trouble = "expired" | "notLoaded" | null;

/**
 * The proctoring events (PRD §71), the worst first, each with its footage inside it (C9-12,
 * ADR-0172): what was on the screen, the candidate and the room, on the dark stage every
 * recording sits on. A moment without pictures is one line. A reviewer confirms or dismisses
 * each with a reason; a dismissed one stays, marked. Opening the tab is the audited look, so the
 * pictures load at once, from five-minute links. Kinds in `hidden` are shown elsewhere (the apps
 * list's records, C8-27).
 */
export function ProctoringEvents({
  id,
  anchor,
  canReview,
  onJump,
  hidden,
}: {
  id: string;
  anchor: string | null;
  canReview: boolean;
  onJump: (ms: number) => void;
  hidden?: ReadonlySet<string>;
}) {
  const t = useTranslations("evaluation.events");
  const footage = useTranslations("evaluation.footage");
  const words = useMomentWords(anchor);
  const queryClient = useQueryClient();
  const heading = useId();
  const [enlarged, setEnlarged] = useState<string | null>(null);
  const [reviewing, setReviewing] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<ReadonlySet<string | null>>(new Set());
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

  const items = evidence.data?.items ?? [];
  const groups = groupMoments(
    events.data?.pages.flatMap((page) => page.events) ?? [],
    items,
    hidden,
  );
  // In the order they are on the page, which is the order the enlarged ones go in.
  const shown = groups.flatMap((group) =>
    group.moments.flatMap((moment) =>
      tilesOf(moment).flatMap(({ picture }) => (picture ? [{ picture, moment, group }] : [])),
    ),
  );
  const untaken = items.filter(
    (item) => item.origin === "server" && !item.url && item.ref?.status === "requested",
  ).length;
  // Every page first: a kind that only shows up on the last one may be the worst.
  const reading =
    events.isPending || evidence.isPending || (events.hasNextPage && !events.isFetchNextPageError);
  const troubleOf = (url: string): Trouble =>
    expired.has(url) ? "expired" : failed.has(url) ? "notLoaded" : null;
  const onError = (url: string) => {
    const late = Date.now() - evidence.dataUpdatedAt >= LINK_LIFETIME_MS - LINK_MARGIN_MS;
    (late ? setExpired : setFailed)((now) => new Set(now).add(url));
  };

  return (
    <section aria-labelledby={heading}>
      <SectionHeading id={heading} title={t("title")}>
        <p className="max-w-3xl text-muted-foreground text-sm">{t("signals")}</p>
        {events.data?.pages[0]?.browser ? <p className="text-sm">{t("browser")}</p> : null}
        {shown.length > 0 ? (
          <p className="max-w-3xl text-muted-foreground text-xs">{footage("privacy")}</p>
        ) : null}
        {untaken > 0 ? (
          <p className="text-muted-foreground text-xs">{footage("untaken", { count: untaken })}</p>
        ) : null}
      </SectionHeading>
      <div className="grid gap-3">
        {shown.some(({ picture }) => expired.has(picture.url)) ? (
          <Notice
            text={footage("expiredLead")}
            action={footage("reload")}
            pending={evidence.isFetching}
            onAction={() => {
              setExpired(new Set());
              void evidence.refetch();
            }}
          />
        ) : null}
        {evidence.isError ? (
          <Notice
            text={footage("loadFailed")}
            action={t("retry")}
            pending={evidence.isFetching}
            onAction={() => void evidence.refetch()}
          />
        ) : null}
        {events.isFetchNextPageError ? (
          <Notice
            text={t("partFailed")}
            action={t("retry")}
            pending={events.isFetchingNextPage}
            onAction={() => void events.fetchNextPage()}
          />
        ) : null}
        {reading ? (
          <Skeleton className="h-48 w-full rounded-2xl" />
        ) : events.isError && !events.data ? (
          <Notice
            text={t("loadFailed")}
            action={t("retry")}
            pending={events.isFetching}
            onAction={() => void events.refetch()}
          />
        ) : groups.length === 0 ? (
          <p className="surface-card px-5 py-4 text-muted-foreground text-sm">{t("empty")}</p>
        ) : (
          groups.map((group) => {
            const all = expanded.has(group.kind) || group.moments.length <= MOMENTS_SHOWN;
            const moments = all ? group.moments : group.moments.slice(0, MOMENTS_SHOWN);
            const name = words.group(group);
            return (
              <div key={group.kind ?? "others"} className="surface-card overflow-hidden">
                <div className="flex flex-wrap items-center gap-2 border-separator border-b px-4 py-2.5 text-sm">
                  {group.kind === null ? null : <Severity of={group.severity} />}
                  <h4 className="font-semibold">{name}</h4>
                  {group.kind === null ? null : (
                    <span className="ms-auto text-muted-foreground text-xs tabular-nums">
                      {t("times", { count: group.moments.length })}
                    </span>
                  )}
                </div>
                <ol aria-label={name} className="divide-y divide-separator">
                  {moments.map((moment) => (
                    <MomentRow
                      key={moment.key}
                      interviewId={id}
                      group={group}
                      moment={moment}
                      anchor={anchor}
                      onJump={onJump}
                      picturesKnown={evidence.isSuccess}
                      troubleOf={troubleOf}
                      onError={onError}
                      onEnlarge={(picture) => setEnlarged(picture.item.id)}
                      reviewing={reviewing === moment.key}
                      onReview={
                        canReview && moment.event
                          ? () => setReviewing(reviewing === moment.key ? null : moment.key)
                          : null
                      }
                      onReviewed={() => setReviewing(null)}
                      onReviewSettled={() =>
                        void queryClient.invalidateQueries({ queryKey: reviewKeys.events(id) })
                      }
                    />
                  ))}
                </ol>
                {all ? null : (
                  <div className="border-separator border-t px-2.5 py-1.5">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setExpanded(new Set(expanded).add(group.kind))}
                    >
                      {t("moreOfKind", { count: group.moments.length - moments.length })}
                    </Button>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
      <Enlarged
        shown={shown}
        openId={enlarged}
        anchor={anchor}
        onOpen={(picture) => setEnlarged(picture?.item.id ?? null)}
      />
    </section>
  );
}

function Severity({ of }: { of: ProctorEvent["severity"] }) {
  const t = useTranslations("interviews.proctoring.severity");
  return <SeverityBadge severity={of} label={t(of)} />;
}

/** Something that couldn't be shown, and the way to try again. */
function Notice({
  text,
  action,
  pending,
  onAction,
}: {
  text: string;
  action: string;
  pending: boolean;
  onAction: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-surface-muted px-4 py-2.5">
      <p className="text-sm">{text}</p>
      <Button size="sm" variant="secondary" disabled={pending} onClick={onAction}>
        {action}
      </Button>
    </div>
  );
}

/** What a kind and a moment are called, and when the moment was. */
function useMomentWords(anchor: string | null) {
  const t = useTranslations("evaluation.footage");
  const names = useTranslations("interviews.proctoring.events");
  const kind = (key: string) =>
    names.has(key as "FACE_ABSENT") ? names(key as "FACE_ABSENT") : key;
  /** What sets a moment apart from the others of its kind: which way they looked, which app. */
  const detail = (event: ProctorEvent | undefined): string | null => {
    if (event?.event !== LOOK_AWAY) return appOf(event);
    const direction = DIRECTIONS.find((one) => one === event.details?.direction);
    return t(`looked.${direction ?? "away"}`);
  };
  return {
    group: (group: MomentGroup) => (group.kind === null ? t("others") : kind(group.kind)),
    detail,
    /** A moment in full, for whoever can't see the heading it is under. */
    full: (event: ProctorEvent | undefined): string => {
      if (!event) return t("others");
      const more = detail(event);
      if (event.event === LOOK_AWAY && more) return more;
      const name = kind(kindOf(event));
      return more ? t("withApp", { name, app: more }) : name;
    },
    time: (event: ProctorEvent | undefined): string => {
      const offset = event ? eventOffset(anchor, event.started_at) : null;
      return offset === null ? DASH : clock(Math.max(0, offset));
    },
  };
}

/** One moment: when, what, for how long and what a reviewer made of it, on one line; then its
 * pictures, if any were taken. */
function MomentRow({
  interviewId,
  group,
  moment,
  anchor,
  onJump,
  picturesKnown,
  troubleOf,
  onError,
  onEnlarge,
  reviewing,
  onReview,
  onReviewed,
  onReviewSettled,
}: {
  interviewId: string;
  group: MomentGroup;
  moment: Moment;
  anchor: string | null;
  onJump: (ms: number) => void;
  /** The pictures were loaded, so an event without any really has none. */
  picturesKnown: boolean;
  troubleOf: (url: string) => Trouble;
  onError: (url: string) => void;
  onEnlarge: (picture: Picture) => void;
  reviewing: boolean;
  onReview: (() => void) | null;
  onReviewed: () => void;
  onReviewSettled: () => void;
}) {
  const t = useTranslations("evaluation.events");
  const footage = useTranslations("evaluation.footage");
  const statuses = useTranslations("interviews.proctoring");
  const duration = useDuration();
  const words = useMomentWords(anchor);
  const { event } = moment;
  const detail = words.detail(event) ?? (group.kind === null && event ? words.full(event) : null);
  const tiles = tilesOf(moment);
  const dismissed =
    event?.review_status === "false_positive" || event?.review_status === "not_relevant";
  // A look-away is always photographed, and evidence was counted for the others.
  const missing =
    picturesKnown &&
    tiles.length === 0 &&
    event !== undefined &&
    (event.event === LOOK_AWAY || event.evidence_count > 0);

  return (
    <li className="grid gap-2.5 px-4 py-2.5">
      {event ? (
        <div className="flex min-h-8 flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
          <MomentButton
            at={event.started_at}
            anchor={anchor}
            onJump={onJump}
            label={(time) => footage("jump", { time, name: words.full(event) })}
          />
          {detail ? <span className="break-all font-medium">{detail}</span> : null}
          {moment.alerts.length > 1 ? (
            <span className="text-muted-foreground tabular-nums">
              {footage("alerts", { count: moment.alerts.length })}
            </span>
          ) : null}
          {event.duration_ms ? (
            <span className="text-muted-foreground tabular-nums">
              {duration(event.duration_ms)}
            </span>
          ) : null}
          {group.kind !== null && event.severity !== group.severity ? (
            <Severity of={event.severity} />
          ) : null}
          {event.review_status !== "pending" ? (
            <Badge tone={dismissed ? "neutral" : "info"}>
              {statuses(`outcome.${event.review_status}`)}
            </Badge>
          ) : null}
          {missing ? <span className="text-muted-foreground">{footage("none")}</span> : null}
          {onReview ? (
            <Button
              className="ms-auto"
              size="sm"
              variant="ghost"
              aria-expanded={reviewing}
              onClick={onReview}
            >
              {t("review")}
            </Button>
          ) : null}
        </div>
      ) : null}
      {event?.review ? (
        <p className="text-muted-foreground text-xs">
          {statuses("reviewedWith", { reason: event.review.reason })}
        </p>
      ) : null}
      {tiles.length > 0 ? (
        <div className="media-stage grid grid-cols-1 gap-2 p-2 sm:grid-cols-3">
          {tiles.map(({ slot, picture }) => (
            <figure
              key={picture?.item.id ?? slot}
              className="grid content-start gap-1.5 text-[var(--stage-muted)]"
            >
              <PictureTile
                picture={picture}
                trouble={picture ? troubleOf(picture.url) : null}
                name={words.full(event)}
                time={words.time(event)}
                onError={onError}
                onEnlarge={onEnlarge}
              />
              <figcaption className="px-1 pb-0.5 text-xs">{sourceName(footage, slot)}</figcaption>
            </figure>
          ))}
        </div>
      ) : null}
      {onReview && reviewing ? (
        <EventReview
          interviewId={interviewId}
          alerts={moment.alerts}
          onSaved={onReviewed}
          onSettled={onReviewSettled}
        />
      ) : null}
    </li>
  );
}

type FootageWords = ReturnType<typeof useTranslations<"evaluation.footage">>;
const sourceName = (t: FootageWords, slot: Slot) => t(`sources.${slot}`);

function PictureTile({
  picture,
  trouble,
  name,
  time,
  onError,
  onEnlarge,
}: {
  picture: Picture | undefined;
  trouble: Trouble;
  name: string;
  time: string;
  onError: (url: string) => void;
  onEnlarge: (picture: Picture) => void;
}) {
  const t = useTranslations("evaluation.footage");
  if (!picture || trouble) {
    return (
      <div className="grid aspect-video place-content-center justify-items-center gap-1.5 rounded-lg border border-white/10 px-3 text-center text-sm">
        <ImageOff aria-hidden className="size-5 opacity-60" />
        {t(trouble ?? "notCaptured")}
      </div>
    );
  }
  const source = sourceName(t, picture.slot);
  return (
    <button
      type="button"
      onClick={() => onEnlarge(picture)}
      aria-label={t("enlarge", { source, time })}
      className="block w-full cursor-zoom-in overflow-hidden rounded-lg outline-offset-2 focus-visible:outline-2 focus-visible:outline-[var(--stage-foreground)]"
    >
      {/* biome-ignore lint/performance/noImgElement: a five-minute signed link to private storage, not an asset Next.js could optimise */}
      <img
        key={picture.url}
        src={picture.url}
        alt={t("alt", { source, time, name })}
        loading="lazy"
        onError={() => onError(picture.url)}
        className="aspect-video w-full object-contain"
      />
    </button>
  );
}

/** A picture at its full size, with the ones before and after it on the page. */
function Enlarged({
  shown,
  openId,
  anchor,
  onOpen,
}: {
  shown: readonly { picture: Picture; moment: Moment }[];
  openId: string | null;
  anchor: string | null;
  onOpen: (picture: Picture | null) => void;
}) {
  const t = useTranslations("evaluation.footage");
  const words = useMomentWords(anchor);
  const index = shown.findIndex((one) => one.picture.item.id === openId);
  const open = shown[index];
  if (!open) return null;
  const { picture, moment } = open;
  const source = sourceName(t, picture.slot);
  const time = words.time(moment.event);
  const name = words.full(moment.event);
  const step = (by: number) => onOpen(shown[index + by]?.picture ?? picture);
  return (
    <Dialog open onOpenChange={(next) => (next ? undefined : onOpen(null))}>
      <DialogContent
        title={name}
        description={t("caption", { source, time })}
        closeLabel={t("close")}
        className="w-[min(64rem,calc(100vw-2rem))]"
        footer={
          <>
            <Button asChild size="sm" variant="ghost">
              <a href={picture.url} target="_blank" rel="noreferrer">
                {t("openNewTab")}
              </a>
            </Button>
            <Button size="sm" variant="secondary" disabled={index === 0} onClick={() => step(-1)}>
              {t("previous")}
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={index >= shown.length - 1}
              onClick={() => step(1)}
            >
              {t("next")}
            </Button>
          </>
        }
      >
        {/* biome-ignore lint/performance/noImgElement: a five-minute signed link to private storage, not an asset Next.js could optimise */}
        <img
          src={picture.url}
          alt={t("alt", { source, time, name })}
          className="media-stage max-h-[70vh] w-full object-contain"
        />
        <p className="text-muted-foreground text-xs tabular-nums">
          {t("position", { index: index + 1, total: shown.length })}
        </p>
      </DialogContent>
    </Dialog>
  );
}
