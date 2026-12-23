"use client";

import { Button, cn, Label, NativeSelect, Textarea } from "@hirevion/ui";
import { CalendarCheck, CircleAlert } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useMemo, useRef, useState } from "react";
import { clockRange, ownTimeZone, timeZones, zoneLabel } from "@/ui/zones";
import {
  chooseTime,
  giveUpTime,
  noTimeSuits,
  type PortalTimes,
  readTimes,
  type TimesResult,
} from "./api";
import { CalendarAdd } from "./calendar-add";

type Slot = PortalTimes["free"][number];
/** Days shown at first; the rest come with a button. */
const FIRST_DAYS = 7;
const REFRESH_MS = 60_000;

/** The times by the day they are on in `zone`, in order. */
function byDay(slots: Slot[], zone: string): { day: string; slots: Slot[] }[] {
  const key = new Intl.DateTimeFormat("en-CA", { timeZone: zone, dateStyle: "short" });
  const days = new Map<string, Slot[]>();
  for (const slot of slots) {
    const day = key.format(new Date(slot.starts_at));
    days.set(day, [...(days.get(day) ?? []), slot]);
  }
  return [...days].map(([day, own]) => ({ day, slots: own }));
}

/**
 * A candidate's time for an interview (Q109, ADR-0122): the free times in their own time zone,
 * the one they have, moving and giving it up, and saying that none suits them.
 */
export function TimePicker({ initial, company }: { initial: PortalTimes; company: string }) {
  const t = useTranslations("portal.times");
  const locale = useLocale();
  const id = useId();
  const [times, setTimes] = useState(initial);
  const [zone, setZone] = useState(initial.timezone);
  const [picked, setPicked] = useState<string | null>(null);
  const [moving, setMoving] = useState(false);
  const [asking, setAsking] = useState(false);
  const [allDays, setAllDays] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [notice, setNotice] = useState<"booked" | "givenUp" | null>(null);
  const top = useRef<HTMLDivElement>(null);
  // The server doesn't know where the candidate is: their computer does, once the page is there.
  useEffect(() => setZone(ownTimeZone()), []);
  useEffect(() => {
    const timer = setInterval(async () => {
      if (document.visibilityState !== "visible") return;
      const answer = await readTimes(initial.interview_id);
      if (answer.ok) setTimes(answer.times);
    }, REFRESH_MS);
    return () => clearInterval(timer);
  }, [initial.interview_id]);

  const zones = useMemo(
    () =>
      timeZones(zone).map((one) => ({
        value: one,
        label: zoneLabel(one, new Date(initial.now), locale),
      })),
    [zone, initial.now, locale],
  );
  const dayText = new Intl.DateTimeFormat(locale, { timeZone: zone, dateStyle: "full" });
  const moment = new Intl.DateTimeFormat(locale, {
    timeZone: zone,
    dateStyle: "medium",
    timeStyle: "short",
  });
  const range = (slot: Slot) =>
    clockRange(new Date(slot.starts_at), new Date(slot.ends_at), locale, zone);
  const day = (slot: Slot) => dayText.format(new Date(slot.starts_at));
  const when = (value: string) => moment.format(new Date(value));

  const days = byDay(times.free, zone);
  const shown = allDays ? days : days.slice(0, FIRST_DAYS);
  const slot = times.free.find((one) => one.id === picked) ?? null;
  const choosing = times.booked === null || moving;

  async function run(call: Promise<TimesResult>): Promise<boolean> {
    setBusy(true);
    setProblem(null);
    setNotice(null);
    const answer = await call;
    if (answer.ok) {
      setTimes(answer.times);
    } else {
      setProblem(t(`errors.${answer.reason}`));
      // What they saw is no longer how it is.
      const now = await readTimes(times.interview_id);
      if (now.ok) setTimes(now.times);
      setPicked(null);
    }
    setBusy(false);
    top.current?.focus();
    return answer.ok;
  }
  async function book(event: FormEvent) {
    event.preventDefault();
    if (!slot) return;
    if (await run(chooseTime(times.interview_id, slot.id, zone))) {
      setMoving(false);
      setPicked(null);
      setNotice("booked");
    }
  }
  async function giveUp() {
    if (await run(giveUpTime(times.interview_id))) setNotice("givenUp");
    setAsking(false);
  }

  return (
    <div className="grid gap-6">
      <div ref={top} tabIndex={-1} className="grid gap-3 outline-none empty:hidden">
        {problem ? (
          <p role="alert" className="flex gap-2 rounded-md bg-danger-subtle px-3 py-2 text-sm">
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden />
            {problem}
          </p>
        ) : null}
        {notice ? (
          <p role="status" className="flex gap-2 rounded-md bg-success-subtle px-3 py-2 text-sm">
            <CalendarCheck className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
            {notice === "booked" ? `${t("booked")}. ${t("bookedHint")}` : t("givenUp")}
          </p>
        ) : null}
      </div>
      <div className="grid max-w-md gap-1.5">
        <Label htmlFor={`${id}-zone`}>{t("zone")}</Label>
        <NativeSelect
          id={`${id}-zone`}
          value={zone}
          onChange={(event) => setZone(event.target.value)}
          options={zones}
        />
      </div>
      {times.booked ? (
        <section
          aria-labelledby={`${id}-yours`}
          className="grid gap-3 surface-card bg-surface p-5 text-sm"
        >
          <h2 id={`${id}-yours`} className="text-muted-foreground">
            {t("yours")}
          </h2>
          <p className="font-semibold text-lg">
            {t("chosen", { day: day(times.booked), time: range(times.booked) })}
          </p>
          <p>{t("start")}</p>
          {times.calendar ? (
            <CalendarAdd interviewId={times.interview_id} links={times.calendar} />
          ) : null}
          {times.can_change && times.change_until ? (
            <>
              <p className="text-muted-foreground">
                {t("changeUntil", { time: when(times.change_until) })}
              </p>
              {asking ? (
                <div className="grid gap-3 rounded-md bg-surface-muted p-4">
                  <p>{t("giveUpAsk")}</p>
                  <div className="flex flex-wrap gap-2">
                    <Button variant="danger" disabled={busy} onClick={giveUp}>
                      {t("giveUpYes")}
                    </Button>
                    <Button variant="ghost" onClick={() => setAsking(false)}>
                      {t("keep")}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="secondary"
                    aria-expanded={moving}
                    onClick={() => setMoving((now) => !now)}
                  >
                    {moving ? t("keep") : t("change")}
                  </Button>
                  <Button variant="ghost" onClick={() => setAsking(true)}>
                    {t("giveUp")}
                  </Button>
                </div>
              )}
            </>
          ) : (
            <p>
              {t("tooLate")}{" "}
              <Link
                href={`/requests?kind=reschedule&interview=${encodeURIComponent(times.interview_id)}`}
                className="font-medium text-primary underline"
              >
                {t("ask", { company })}
              </Link>
            </p>
          )}
        </section>
      ) : null}
      {choosing ? (
        <>
          {days.length > 0 ? (
            <form method="post" noValidate onSubmit={book} className="grid gap-6">
              {times.choose_until ? (
                <p className="text-muted-foreground text-sm">
                  {t("until", { time: when(times.choose_until) })}
                </p>
              ) : null}
              {shown.map(({ day: key, slots }) => (
                <fieldset key={key} className="grid gap-2">
                  <legend className="mb-2 font-medium">{slots[0] ? day(slots[0]) : key}</legend>
                  <div className="flex flex-wrap gap-2">
                    {slots.map((one) => (
                      <label
                        key={one.id}
                        className={cn(
                          "relative inline-flex min-h-11 cursor-pointer items-center rounded-lg border border-input bg-surface px-3.5 text-sm tabular-nums",
                          "hover:border-primary has-focus-visible:outline-2 has-focus-visible:outline-ring has-focus-visible:outline-offset-2",
                          "has-checked:border-primary has-checked:bg-primary has-checked:text-primary-foreground",
                        )}
                      >
                        <input
                          type="radio"
                          name={`${id}-time`}
                          value={one.id}
                          checked={picked === one.id}
                          onChange={() => setPicked(one.id)}
                          className="absolute inset-0 cursor-pointer opacity-0"
                        />
                        {range(one)}
                      </label>
                    ))}
                  </div>
                </fieldset>
              ))}
              {days.length > shown.length ? (
                <Button
                  type="button"
                  variant="secondary"
                  className="w-fit"
                  onClick={() => setAllDays(true)}
                >
                  {t("more", { count: days.length - shown.length })}
                </Button>
              ) : null}
              <div className="sticky bottom-0 flex flex-wrap items-center justify-between gap-3 border-border border-t bg-background py-4">
                <p className="text-sm" aria-live="polite">
                  {slot ? t("chosen", { day: day(slot), time: range(slot) }) : t("pick")}
                </p>
                <Button type="submit" disabled={busy || !slot}>
                  {times.booked ? t("move") : t("book")}
                </Button>
              </div>
            </form>
          ) : null}
          <NoneSuits
            times={times}
            company={company}
            empty={days.length === 0}
            busy={busy}
            onSend={(note) => run(noTimeSuits(times.interview_id, note))}
          />
        </>
      ) : null}
    </div>
  );
}

/** "None of these suits me", with room for when they could. */
function NoneSuits({
  times,
  company,
  empty,
  busy,
  onSend,
}: {
  times: PortalTimes;
  company: string;
  empty: boolean;
  busy: boolean;
  onSend: (note: string) => Promise<boolean>;
}) {
  const t = useTranslations("portal.times.none");
  const id = useId();
  const [note, setNote] = useState("");
  return (
    <section
      aria-labelledby={`${id}-title`}
      className="grid gap-3 border-border border-t pt-6 text-sm"
    >
      <h2 id={`${id}-title`} className="font-semibold text-base">
        {empty ? t("titleEmpty") : t("title")}
      </h2>
      {times.no_time_at ? (
        <p role="status">{t("told", { company })}</p>
      ) : (
        <form
          method="post"
          noValidate
          className="grid max-w-md gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            void onSend(note.trim());
          }}
        >
          <p>{t("hint", { company })}</p>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-note`}>{t("label")}</Label>
            <Textarea
              id={`${id}-note`}
              rows={2}
              maxLength={500}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </div>
          <Button type="submit" variant="secondary" className="w-fit" disabled={busy}>
            {t("send")}
          </Button>
        </form>
      )}
    </section>
  );
}
