"use client";

import type { components } from "@hirevion/api-client";
import {
  Badge,
  type BadgeTone,
  buttonVariants,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@hirevion/ui";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { rangeText } from "@/ui/zones";
import { CalendarAdd } from "./calendar-add";
import { countdownParts, windowPhase } from "./countdown";

export type PortalInterview = components["schemas"]["PortalInterviewItem"];

// The statuses whose window still matters to the candidate.
const COUNTING = new Set(["invited", "in_progress", "interrupted"]);
// An interview that has run (or was called off) can't be moved: the API refuses it too.
const NOT_RESCHEDULABLE = new Set(["completed", "evaluating", "evaluated", "cancelled"]);
const TONES: Record<string, BadgeTone> = {
  invited: "info",
  in_progress: "warning",
  interrupted: "warning",
  completed: "success",
  evaluating: "success",
  evaluated: "success",
  expired: "neutral",
  cancelled: "neutral",
  abandoned: "neutral",
};
const STATUSES = new Set([...Object.keys(TONES), "scheduled"]);

/** The server's clock, moving: the countdown never trusts the candidate's own clock. */
function useServerNow(serverNow: string): number {
  const start = Date.parse(serverNow);
  const [now, setNow] = useState(start);
  useEffect(() => {
    const offset = start - Date.now();
    const timer = setInterval(() => setNow(Date.now() + offset), 1_000);
    return () => clearInterval(timer);
  }, [start]);
  return now;
}

function useWindowText(interview: PortalInterview): string {
  const locale = useLocale();
  const timeZone = interview.timezone;
  const format = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone,
  });
  const opens = new Date(interview.starts_at);
  const zone =
    new Intl.DateTimeFormat(locale, { timeZone, timeZoneName: "short" })
      .formatToParts(opens)
      .find((part) => part.type === "timeZoneName")?.value ?? timeZone;
  const closes = new Date(interview.expires_at);
  // A chosen time is on one day: its date is said once.
  const range = interview.booking
    ? rangeText(format, opens, closes)
    : `${format.format(opens)} – ${format.format(closes)}`;
  return `${range} (${zone})`;
}

export function InterviewCard({
  interview,
  serverNow,
}: {
  interview: PortalInterview;
  serverNow: string;
}) {
  const t = useTranslations("portal.interviews");
  const units = useTranslations("portal.countdown");
  const now = useServerNow(serverNow);
  const locale = useLocale();
  const window = useWindowText(interview);
  // As the API's `window_end`: one already started may finish its full duration after the
  // window's end.
  const started = interview.status === "in_progress" || interview.status === "interrupted";
  const closesAt =
    Date.parse(interview.expires_at) + (started ? interview.duration_minutes * 60_000 : 0);
  const { phase, ms } = windowPhase(now, Date.parse(interview.starts_at), closesAt);
  const time = countdownParts(ms)
    .map(([unit, n]) => units(unit, { n }))
    .join(" ");
  const counting = COUNTING.has(interview.status);
  // They choose the time themselves (ADR-0122): first there is none, then it is theirs.
  const own = interview.booking ?? null;
  const awaits = own !== null && !own.booked;
  const timesHref = `/interviews/${encodeURIComponent(interview.id)}/times`;
  const until = new Intl.DateTimeFormat(locale, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: interview.timezone,
    timeZoneName: "short",
  });
  const status = STATUSES.has(interview.status)
    ? t(`status.${interview.status}` as "status.invited")
    : interview.status;

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle className="text-lg">{interview.job_title}</CardTitle>
        <Badge tone={TONES[interview.status] ?? "neutral"}>{status}</Badge>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[max-content_1fr]">
          {awaits ? null : (
            <>
              <dt className="text-muted-foreground">{own ? t("yours") : t("window")}</dt>
              <dd>{window}</dd>
            </>
          )}
          <dt className="text-muted-foreground">{t("durationLabel")}</dt>
          <dd>{t("duration", { minutes: interview.duration_minutes })}</dd>
          <dt className="text-muted-foreground">{t("languageLabel")}</dt>
          <dd>{t(`language.${interview.language}`)}</dd>
        </dl>
        {awaits ? (
          <div className="grid gap-3 rounded-md bg-surface-muted p-4">
            <p className="font-medium">
              {t("chooseUntil", { time: until.format(new Date(interview.expires_at)) })}
            </p>
            <p>{own?.no_time_at ? t("noTime") : t("chooseHint")}</p>
            <Link href={timesHref} className={buttonVariants({ className: "w-fit" })}>
              {t("choose")}
            </Link>
          </div>
        ) : counting ? (
          <p className="font-medium">
            {phase === "before"
              ? t("opensIn", { time })
              : phase === "open"
                ? t("closesIn", { time })
                : t("closed")}
          </p>
        ) : null}
        {counting && interview.browser_link ? (
          <p className="text-muted-foreground">
            {awaits
              ? t("inBrowserLater")
              : t.rich("inBrowser", {
                  link: (text) => (
                    <a
                      href={interview.browser_link ?? ""}
                      className="font-medium text-primary underline"
                    >
                      {text}
                    </a>
                  ),
                })}
          </p>
        ) : null}
        {counting && interview.can_take && phase === "open" ? (
          <p className="rounded-md bg-success-subtle px-3 py-2">
            {own
              ? t("startAt", { time: until.format(new Date(interview.expires_at)) })
              : t("ready")}
          </p>
        ) : null}
        <p className="text-muted-foreground">{t("records", { what: interview.recorded })}</p>
        <div className="flex flex-wrap gap-4">
          {counting ? (
            <Link href="/download" className="font-medium text-primary underline">
              {t("getApp")}
            </Link>
          ) : null}
          {own ? (
            awaits ? null : (
              <Link href={timesHref} className="font-medium text-primary underline">
                {t("change")}
              </Link>
            )
          ) : NOT_RESCHEDULABLE.has(interview.status) ? null : (
            <Link
              href={`/requests?kind=reschedule&interview=${encodeURIComponent(interview.id)}`}
              className="font-medium text-primary underline"
            >
              {t("reschedule")}
            </Link>
          )}
        </div>
        {interview.calendar ? (
          <CalendarAdd interviewId={interview.id} links={interview.calendar} />
        ) : null}
        <p className="text-muted-foreground text-xs">{interview.reference}</p>
      </CardContent>
    </Card>
  );
}
