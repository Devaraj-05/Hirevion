"use client";

import { Button, cn, IconButton, Input, Label, NativeSelect } from "@hirevion/ui";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronDown, Plus, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useId, useMemo, useState } from "react";
import { momentAt, ownTimeZone, timeZones, zoneLabel } from "@/ui/zones";
import { type BookingOffer, bookingKeys, previewTimes } from "./booking-api";

const DAY_MS = 86_400_000;
const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;
const LEADS = [0, 60, 120, 240, 720, 1440, 2880] as const;
const GAPS = [0, 5, 10, 15, 30, 60] as const;
const PER_TIME_MAX = 200;

/** A day as a date field writes it, in the reader's own calendar. */
export function dateValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export interface OfferDraft {
  firstDay: string;
  lastDay: string;
  weekdays: number[];
  opens: string;
  closes: string;
  perTime: string;
  gap: number;
  notice: number;
  change: number;
  /** The last day to choose on; empty: until the last time. */
  bookBy: string;
  zone: string;
  /** Single times, besides the days and hours. */
  extra: string[];
  /** Times that were taken out by hand. */
  leaveOut: string[];
}

export function newOffer(now = Date.now()): OfferDraft {
  return {
    firstDay: dateValue(new Date(now + DAY_MS)),
    lastDay: dateValue(new Date(now + 7 * DAY_MS)),
    weekdays: [0, 1, 2, 3, 4],
    opens: "10:00",
    closes: "17:00",
    perTime: "5",
    gap: 0,
    notice: 120,
    change: 120,
    bookBy: "",
    zone: ownTimeZone(),
    extra: [],
    leaveOut: [],
  };
}

/** What is wrong with the days and hours, as a text's key; null when nothing is. */
function daysProblem(draft: OfferDraft): "missing" | "days" | "hours" | null {
  if (!draft.firstDay || !draft.lastDay || !draft.opens || !draft.closes) return "missing";
  if (draft.lastDay < draft.firstDay) return "days";
  return draft.closes <= draft.opens ? "hours" : null;
}

/** What the API gets, or null while something is missing or can't be right. */
export function toOffer(draft: OfferDraft, slotMinutes: number): BookingOffer | null {
  const perTime = Number(draft.perTime);
  const byDays = draft.weekdays.length > 0;
  if (
    (byDays ? daysProblem(draft) !== null : draft.extra.length === 0) ||
    !(Number.isInteger(perTime) && perTime >= 1 && perTime <= PER_TIME_MAX)
  ) {
    return null;
  }
  return {
    timezone: draft.zone,
    slot_minutes: slotMinutes,
    per_time: perTime,
    notice_minutes: draft.notice,
    change_minutes: draft.change,
    // To the end of that day where the recruiter is.
    book_by: draft.bookBy ? new Date(`${draft.bookBy}T23:59:00`).toISOString() : null,
    pattern: byDays
      ? {
          weekdays: draft.weekdays,
          first_day: draft.firstDay,
          last_day: draft.lastDay,
          opens: draft.opens,
          closes: draft.closes,
          gap_minutes: draft.gap,
        }
      : null,
    times: draft.extra.filter(
      (one) => !draft.leaveOut.some((other) => Date.parse(other) === Date.parse(one)),
    ),
    leave_out: draft.leaveOut,
  };
}

/** The times an offer comes to, with those left out still among them, so they can be put back. */
export function useOfferTimes(draft: OfferDraft, slotMinutes: number, enabled: boolean) {
  const offer = toOffer({ ...draft, leaveOut: [] }, slotMinutes);
  const found = useQuery({
    queryKey: bookingKeys.preview(offer as BookingOffer),
    queryFn: () => previewTimes(offer as BookingOffer),
    enabled: enabled && offer !== null,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
    retry: false,
  });
  const all = offer && !found.isError ? (found.data ?? []) : [];
  const out = new Set(draft.leaveOut.map((one) => Date.parse(one)));
  return {
    all,
    kept: all.filter((one) => !out.has(Date.parse(one))),
    problem: found.error,
    waiting: offer !== null && found.isPending,
    valid: offer !== null,
  };
}

/** The days, hours and rules a recruiter offers times with, and what they come to. */
export function BookingFields({
  draft,
  onChange,
  slotMinutes,
  people,
  times,
}: {
  draft: OfferDraft;
  onChange: (draft: OfferDraft) => void;
  slotMinutes: number;
  /** How many candidates choose from them. */
  people: number;
  times: ReturnType<typeof useOfferTimes>;
}) {
  const t = useTranslations("interviews.booking");
  const locale = useLocale();
  const id = useId();
  const [more, setMore] = useState(false);
  const set = (change: Partial<OfferDraft>) => onChange({ ...draft, ...change });
  const zones = useMemo(
    () =>
      timeZones(draft.zone).map((one) => ({
        value: one,
        label: zoneLabel(one, new Date(), locale),
      })),
    [draft.zone, locale],
  );
  // 5 January 2026 was a Monday.
  const weekday = (day: number, width: "short" | "long") =>
    new Intl.DateTimeFormat(locale, { weekday: width, timeZone: "UTC" }).format(
      Date.UTC(2026, 0, 5 + day),
    );
  const perTime = Number(draft.perTime);
  const places = Number.isInteger(perTime) ? times.kept.length * perTime : 0;
  const byDays = draft.weekdays.length > 0 ? daysProblem(draft) : null;
  const problem =
    draft.weekdays.length === 0 && draft.extra.length === 0
      ? t("problems.weekdays")
      : byDays
        ? t(`problems.${byDays}`)
        : !(Number.isInteger(perTime) && perTime >= 1 && perTime <= PER_TIME_MAX)
          ? t("problems.perTime", { max: PER_TIME_MAX })
          : times.problem
            ? t("problems.other")
            : !times.waiting && times.all.length === 0
              ? t("problems.none", { minutes: slotMinutes })
              : null;
  const lead = (minutes: number) =>
    minutes === 0
      ? t("lead.none")
      : minutes % 1440 === 0
        ? t("lead.days", { count: minutes / 1440 })
        : t("lead.hours", { count: minutes / 60 });

  return (
    <div className="grid gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-first`}>{t("firstDay")}</Label>
          <Input
            id={`${id}-first`}
            type="date"
            value={draft.firstDay}
            onChange={(event) => set({ firstDay: event.target.value })}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-last`}>{t("lastDay")}</Label>
          <Input
            id={`${id}-last`}
            type="date"
            min={draft.firstDay}
            value={draft.lastDay}
            onChange={(event) => set({ lastDay: event.target.value })}
          />
        </div>
      </div>
      <fieldset>
        <legend className="mb-1.5 font-medium text-sm">{t("weekdays")}</legend>
        <div className="flex flex-wrap gap-1.5">
          {WEEKDAYS.map((day) => {
            const on = draft.weekdays.includes(day);
            return (
              <button
                key={day}
                type="button"
                aria-pressed={on}
                aria-label={weekday(day, "long")}
                onClick={() =>
                  set({
                    weekdays: on
                      ? draft.weekdays.filter((one) => one !== day)
                      : [...draft.weekdays, day].sort(),
                  })
                }
                className={cn(
                  "min-h-9 min-w-12 rounded-md border px-2.5 text-sm",
                  on
                    ? "border-accent bg-accent text-accent-foreground"
                    : "border-input bg-surface hover:border-accent",
                )}
              >
                {weekday(day, "short")}
              </button>
            );
          })}
        </div>
      </fieldset>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-opens`}>{t("opens")}</Label>
          <Input
            id={`${id}-opens`}
            type="time"
            value={draft.opens}
            onChange={(event) => set({ opens: event.target.value })}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-closes`}>{t("closes")}</Label>
          <Input
            id={`${id}-closes`}
            type="time"
            value={draft.closes}
            onChange={(event) => set({ closes: event.target.value })}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-per`}>{t("perTime")}</Label>
          <Input
            id={`${id}-per`}
            type="number"
            inputMode="numeric"
            min={1}
            max={PER_TIME_MAX}
            value={draft.perTime}
            onChange={(event) => set({ perTime: event.target.value })}
          />
        </div>
      </div>
      <div className="grid gap-3">
        <button
          type="button"
          aria-expanded={more}
          aria-controls={`${id}-more`}
          onClick={() => setMore((now) => !now)}
          className="flex w-fit items-center gap-1 text-accent text-sm underline-offset-4 hover:underline"
        >
          {t("more")}
          <ChevronDown className={cn("size-4", more && "rotate-180")} aria-hidden />
        </button>
        <div id={`${id}-more`} hidden={!more} className="grid gap-4 sm:grid-cols-2">
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-notice`}>{t("notice")}</Label>
            <NativeSelect
              id={`${id}-notice`}
              value={String(draft.notice)}
              onChange={(event) => set({ notice: Number(event.target.value) })}
              options={LEADS.map((one) => ({ value: String(one), label: lead(one) }))}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-change`}>{t("change")}</Label>
            <NativeSelect
              id={`${id}-change`}
              value={String(draft.change)}
              onChange={(event) => set({ change: Number(event.target.value) })}
              options={LEADS.map((one) => ({ value: String(one), label: lead(one) }))}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-gap`}>{t("gap")}</Label>
            <NativeSelect
              id={`${id}-gap`}
              value={String(draft.gap)}
              onChange={(event) => set({ gap: Number(event.target.value) })}
              options={GAPS.map((one) => ({
                value: String(one),
                label: one === 0 ? t("noGap") : t("minutes", { count: one }),
              }))}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-by`}>{t("bookBy")}</Label>
            <Input
              id={`${id}-by`}
              type="date"
              max={draft.lastDay}
              value={draft.bookBy}
              onChange={(event) => set({ bookBy: event.target.value })}
            />
          </div>
          <div className="grid gap-1.5 sm:col-span-2">
            <Label htmlFor={`${id}-zone`}>{t("zone")}</Label>
            <NativeSelect
              id={`${id}-zone`}
              value={draft.zone}
              onChange={(event) => set({ zone: event.target.value })}
              options={zones}
            />
          </div>
        </div>
      </div>
      {problem ? (
        <p role="alert" className="text-danger text-xs">
          {problem}
        </p>
      ) : (
        <div className="grid gap-2">
          <p className="text-sm" aria-live="polite">
            {t("comesTo", { times: times.kept.length, places })}{" "}
            {places < people && !times.waiting ? (
              <span className="text-warning">{t("tooFew", { count: people })}</span>
            ) : null}
          </p>
          <TimeChips
            all={times.all}
            leaveOut={draft.leaveOut}
            zone={draft.zone}
            onChange={(leaveOut) => set({ leaveOut })}
          />
          <p className="text-muted-foreground text-xs">
            {t("chipsHint", { zone: zoneLabel(draft.zone, new Date(), locale) })}
          </p>
        </div>
      )}
      <AddTime
        busy={false}
        zone={draft.zone}
        onAdd={async (iso) => set({ extra: [...draft.extra, iso] })}
      />
    </div>
  );
}

/** The times by day; pressing one leaves it out, or puts it back. */
function TimeChips({
  all,
  leaveOut,
  zone,
  onChange,
}: {
  all: string[];
  leaveOut: string[];
  zone: string;
  onChange: (leaveOut: string[]) => void;
}) {
  const t = useTranslations("interviews.booking");
  const days = useDays(all, zone);
  const out = new Set(leaveOut.map((one) => Date.parse(one)));
  return (
    <ul className="grid max-h-52 gap-2 overflow-y-auto rounded-md border border-border p-3">
      {days.map((day) => (
        <li key={day.label} className="grid gap-1 sm:grid-cols-[7.5rem_1fr]">
          <span className="pt-1 text-muted-foreground text-xs">{day.label}</span>
          <span className="flex flex-wrap gap-1">
            {day.times.map((one) => {
              const kept = !out.has(Date.parse(one.iso));
              return (
                <button
                  key={one.iso}
                  type="button"
                  aria-pressed={kept}
                  aria-label={t("chip", { day: day.label, time: one.label })}
                  onClick={() =>
                    onChange(
                      kept
                        ? [...leaveOut, one.iso]
                        : leaveOut.filter((other) => Date.parse(other) !== Date.parse(one.iso)),
                    )
                  }
                  className={cn(
                    "min-h-7 rounded-md px-2 text-xs tabular-nums",
                    kept
                      ? "bg-surface-sunken hover:bg-surface-muted"
                      : "text-muted-foreground line-through hover:bg-surface-muted",
                  )}
                >
                  {one.label}
                </button>
              );
            })}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Moments by the day they are on in `zone`, written for the reader. */
export function useDays(all: string[], zone: string) {
  const locale = useLocale();
  const dayText = new Intl.DateTimeFormat(locale, {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: zone,
  });
  const clock = new Intl.DateTimeFormat(locale, { timeStyle: "short", timeZone: zone });
  const days: { label: string; times: { iso: string; label: string }[] }[] = [];
  for (const iso of all) {
    const date = new Date(iso);
    const label = dayText.format(date);
    if (days.at(-1)?.label !== label) days.push({ label, times: [] });
    days.at(-1)?.times.push({ iso, label: clock.format(date) });
  }
  return days;
}

/** One more time, typed in; for a page that is offered already. */
export function AddTime({
  busy,
  zone,
  onAdd,
}: {
  busy: boolean;
  /** Where the typed time is meant; without it, where the reader is. */
  zone?: string;
  onAdd: (iso: string) => Promise<unknown>;
}) {
  const t = useTranslations("interviews.booking");
  const id = useId();
  const [value, setValue] = useState("");
  function add() {
    if (!value || busy) return;
    void onAdd((zone ? momentAt(value, zone) : new Date(value)).toISOString()).then(
      () => setValue(""),
      () => undefined,
    );
  }
  // Not a form of its own: it is also used inside one.
  return (
    <div className="flex flex-wrap items-end gap-2">
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-at`}>{t("manage.addLabel")}</Label>
        <Input
          id={`${id}-at`}
          type="datetime-local"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter") return;
            event.preventDefault();
            add();
          }}
        />
      </div>
      <Button type="button" variant="secondary" disabled={busy || !value} onClick={add}>
        <Plus className="size-4" aria-hidden />
        {t("manage.add")}
      </Button>
    </div>
  );
}

/** Takes a time back; only for one that nobody has. */
export function RemoveTime({
  label,
  busy,
  onRemove,
}: {
  label: string;
  busy: boolean;
  onRemove: () => void;
}) {
  return <IconButton label={label} icon={<X aria-hidden />} disabled={busy} onClick={onRemove} />;
}
