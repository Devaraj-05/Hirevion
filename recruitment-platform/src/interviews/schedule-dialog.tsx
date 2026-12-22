"use client";

import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  Input,
  Label,
  NativeSelect,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { type JobStatus, setJobStatus } from "@/jobs/api";
import { keys as jobKeys } from "@/jobs/queries";
import { TRANSITIONS } from "@/jobs/status";
import { getInterviewDefaults } from "./api";
import {
  assignInterviews,
  type BulkResult,
  CODING_LANGUAGES,
  type CodingChoice,
  type CodingLanguage,
  interviewKeys,
  isoToLocal,
  localToIso,
} from "./assigned-api";

/** The lengths a recruiter may choose (C8-25: 15 to 90 minutes). */
export const LENGTHS = [15, 20, 30, 45, 60, 75, 90] as const;
const FALLBACK_LENGTH = 45;
const LEVELS = ["easy", "medium", "hard"] as const;
const CODING_MIN = 5;
const CODING_MAX = 45;
/** The least time a coding question leaves for the other questions (the server's rule). */
const CODING_ROOM = 10;
const DAY_MS = 86_400_000;
const MINUTE_MS = 60_000;
const OFF: CodingChoice = {
  enabled: false,
  languages: ["python"],
  minutes: 20,
  difficulty: "medium",
};

function lengthFrom(minutes: number | undefined): number {
  return LENGTHS.find((one) => one === minutes) ?? FALLBACK_LENGTH;
}

/** The job the candidates applied to, when the dialog is opened from it. */
export interface ScheduleJob {
  id: string;
  status: JobStatus;
  /** Whether the reader may change the job's status (`jobs.create`). */
  canOpen: boolean;
}

/** Interviews are only for open jobs (the API skips the rest as `job-not-open`). A draft or
 * paused job is opened first, by a reader who may; any other can't have interviews. */
function jobState(job: ScheduleJob | undefined): "open" | "opens" | "resumes" | "blocked" {
  if (!job || job.status === "open") return "open";
  if (!job.canOpen || !TRANSITIONS[job.status].includes("open")) return "blocked";
  return job.status === "paused" ? "resumes" : "opens";
}

/**
 * "Schedule interviews" (PRD §24, C8-25): the chosen candidates, one window, the length, the
 * coding question and whether to send the invitations now. The organisation's standard
 * interview is used, so no template is chosen. A draft or paused job is opened first. Then it
 * says what was scheduled and who was left out, and why.
 */
export function ScheduleDialog({
  applicationIds,
  names = {},
  job,
  onDone,
  onCancel,
}: {
  applicationIds: string[];
  /** Candidates' names by application, to say who was left out. */
  names?: Record<string, string>;
  job?: ScheduleJob;
  onDone: (result: BulkResult) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("interviews.schedule");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const zone = useTimeZoneName();
  const [kept, setKept] = useState(applicationIds);
  const [startsAt, setStartsAt] = useState(() => {
    const tomorrow = new Date(Date.now() + DAY_MS);
    tomorrow.setMinutes(0, 0, 0);
    return isoToLocal(tomorrow);
  });
  const [expiresAt, setExpiresAt] = useState(() => {
    const tomorrow = new Date(Date.now() + DAY_MS);
    tomorrow.setMinutes(0, 0, 0);
    return isoToLocal(new Date(tomorrow.getTime() + 2 * DAY_MS));
  });
  const [chosenLength, setChosenLength] = useState<number | null>(null);
  const [coding, setCoding] = useState(false);
  const [languages, setLanguages] = useState<CodingLanguage[]>(["python"]);
  const [minutes, setMinutes] = useState("20");
  const [level, setLevel] = useState<CodingChoice["difficulty"]>("medium");
  const [invite, setInvite] = useState(true);
  const defaults = useQuery({
    queryKey: ["interview-defaults"],
    queryFn: getInterviewDefaults,
    staleTime: 5 * 60_000,
  });
  const length = chosenLength ?? lengthFrom(defaults.data?.duration_minutes);
  const state = jobState(job);

  const opens = Date.parse(startsAt);
  const closes = Date.parse(expiresAt);
  const windowError =
    !startsAt || !expiresAt
      ? t("windowMissing")
      : !(closes > opens)
        ? t("windowOrder")
        : closes - opens < length * MINUTE_MS
          ? t("windowShort", { minutes: length })
          : null;
  const codingMax = Math.min(CODING_MAX, length - CODING_ROOM);
  const minutesValue = Number(minutes);
  const minutesError =
    coding &&
    !(Number.isInteger(minutesValue) && minutesValue >= CODING_MIN && minutesValue <= codingMax)
      ? t("coding.minutesInvalid", { max: codingMax, length })
      : null;

  const schedule = useMutation({
    mutationFn: async () => {
      if (job && (state === "opens" || state === "resumes")) {
        queryClient.setQueryData(jobKeys.job(job.id), await setJobStatus(job.id, "open"));
      }
      return assignInterviews({
        application_ids: kept,
        starts_at: localToIso(startsAt),
        expires_at: localToIso(expiresAt),
        duration_minutes: length,
        invite,
        coding: coding
          ? {
              enabled: true,
              languages: languages.length > 0 ? languages : ["python"],
              minutes: minutesValue,
              difficulty: level,
            }
          : OFF,
      });
    },
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: interviewKeys.list });
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
      if (result.created.length > 0) {
        toast.success(t("scheduled", { count: result.created.length }), {});
      }
    },
    onError: problems.show,
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (windowError || minutesError || state === "blocked") return;
    schedule.mutate();
  }

  const result = schedule.data;
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (open) return;
        // Once interviews were made, closing any way reports them, so the lists refresh.
        if (result) onDone(result);
        else onCancel();
      }}
    >
      <DialogContent
        title={t("title", { count: kept.length })}
        {...(result ? {} : { description: t("description") })}
        closeLabel={t("cancel")}
      >
        {result ? (
          <Outcome result={result} invited={invite} names={names} onDone={() => onDone(result)} />
        ) : (
          <form method="post" noValidate onSubmit={submit} className="grid gap-5">
            <div className="grid gap-1.5">
              <p id={`${id}-people`} className="font-medium text-sm">
                {t("people")}
              </p>
              <ul
                aria-labelledby={`${id}-people`}
                className="flex max-h-36 flex-wrap gap-1.5 overflow-y-auto"
              >
                {kept.map((one) => {
                  const name = names[one] || t("someone");
                  return (
                    <li
                      key={one}
                      className="inline-flex min-h-7 items-center gap-1 rounded-lg bg-surface-sunken pr-1 pl-2.5 text-sm"
                    >
                      {name}
                      {kept.length > 1 ? (
                        <button
                          type="button"
                          aria-label={t("leaveOut", { name })}
                          onClick={() => setKept((now) => now.filter((other) => other !== one))}
                          className="grid size-6 place-items-center rounded-md text-muted-foreground hover:bg-surface hover:text-foreground"
                        >
                          <X className="size-3.5" aria-hidden />
                        </button>
                      ) : (
                        <span className="w-1" aria-hidden />
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-starts`}>{t("startsAt")}</Label>
                <Input
                  id={`${id}-starts`}
                  type="datetime-local"
                  value={startsAt}
                  onChange={(event) => setStartsAt(event.target.value)}
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor={`${id}-expires`}>{t("expiresAt")}</Label>
                <Input
                  id={`${id}-expires`}
                  type="datetime-local"
                  value={expiresAt}
                  aria-invalid={windowError ? true : undefined}
                  aria-describedby={windowError ? `${id}-window-error` : undefined}
                  onChange={(event) => setExpiresAt(event.target.value)}
                />
              </div>
              <p className="text-muted-foreground text-xs sm:col-span-2">
                {t("timeZone", { zone: zone(startsAt) })}
              </p>
              {windowError ? (
                <p id={`${id}-window-error`} className="text-danger text-xs sm:col-span-2">
                  {windowError}
                </p>
              ) : null}
            </div>
            <div className="grid w-44 gap-1.5">
              <Label htmlFor={`${id}-length`}>{t("length")}</Label>
              <NativeSelect
                id={`${id}-length`}
                value={String(length)}
                onChange={(event) => setChosenLength(Number(event.target.value))}
                options={LENGTHS.map((one) => ({
                  value: String(one),
                  label: t("lengthOption", { minutes: one }),
                }))}
              />
            </div>
            <div className="grid gap-3 rounded-xl bg-surface-muted p-4">
              <div className="flex items-center gap-2.5">
                <Checkbox
                  id={`${id}-coding`}
                  checked={coding}
                  onCheckedChange={(checked) => setCoding(checked === true)}
                />
                <Label htmlFor={`${id}-coding`}>{t("coding.include")}</Label>
              </div>
              {coding ? (
                <div className="grid gap-4 pl-7">
                  <fieldset className="grid gap-2">
                    <legend className="mb-2 text-muted-foreground text-xs">
                      {t("coding.languagesLabel")}
                    </legend>
                    <div className="flex flex-wrap gap-x-5 gap-y-2">
                      {CODING_LANGUAGES.map((lang) => (
                        <div key={lang} className="flex items-center gap-2">
                          <Checkbox
                            id={`${id}-lang-${lang}`}
                            checked={languages.includes(lang)}
                            onCheckedChange={(checked) =>
                              setLanguages((now) =>
                                checked === true
                                  ? CODING_LANGUAGES.filter(
                                      (one) => one === lang || now.includes(one),
                                    )
                                  : now.filter((one) => one !== lang),
                              )
                            }
                          />
                          <Label htmlFor={`${id}-lang-${lang}`}>
                            {t(`coding.languages.${lang}`)}
                          </Label>
                        </div>
                      ))}
                    </div>
                  </fieldset>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="grid gap-1.5">
                      <Label htmlFor={`${id}-minutes`}>{t("coding.minutes")}</Label>
                      <Input
                        id={`${id}-minutes`}
                        type="number"
                        inputMode="numeric"
                        min={CODING_MIN}
                        max={codingMax}
                        step={1}
                        value={minutes}
                        aria-invalid={minutesError ? true : undefined}
                        aria-describedby={minutesError ? `${id}-minutes-error` : undefined}
                        onChange={(event) => setMinutes(event.target.value)}
                      />
                    </div>
                    <div className="grid gap-1.5">
                      <Label htmlFor={`${id}-level`}>{t("coding.level")}</Label>
                      <NativeSelect
                        id={`${id}-level`}
                        value={level}
                        onChange={(event) =>
                          setLevel(event.target.value as CodingChoice["difficulty"])
                        }
                        options={LEVELS.map((one) => ({
                          value: one,
                          label: t(`coding.levels.${one}`),
                        }))}
                      />
                    </div>
                    {minutesError ? (
                      <p id={`${id}-minutes-error`} className="text-danger text-xs sm:col-span-2">
                        {minutesError}
                      </p>
                    ) : null}
                  </div>
                  <p className="text-muted-foreground text-xs">{t("coding.hint")}</p>
                </div>
              ) : null}
            </div>
            <div className="grid gap-1">
              <div className="flex items-center gap-2.5">
                <Checkbox
                  id={`${id}-invite`}
                  checked={invite}
                  onCheckedChange={(checked) => setInvite(checked === true)}
                />
                <Label htmlFor={`${id}-invite`}>{t("invite")}</Label>
              </div>
              <p className="pl-7 text-muted-foreground text-xs">
                {invite ? t("inviteHint") : t("laterHint")}
              </p>
            </div>
            {job && state !== "open" ? (
              <p className="flex gap-2 rounded-xl bg-warning-subtle px-4 py-3 text-sm">
                <CircleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                <span>
                  {state === "blocked"
                    ? job.status === "draft" || job.status === "paused"
                      ? t(`jobState.ask.${job.status}`)
                      : t("jobState.closed")
                    : t(`jobState.${state}`)}
                </span>
              </p>
            ) : null}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onCancel}>
                {t("cancel")}
              </Button>
              <Button
                type="submit"
                disabled={
                  schedule.isPending ||
                  state === "blocked" ||
                  Boolean(windowError) ||
                  Boolean(minutesError)
                }
              >
                {state === "opens" || state === "resumes"
                  ? t(`submit.${state}.${invite ? "invite" : "schedule"}`)
                  : invite
                    ? t("submitInvite")
                    : t("submitSchedule")}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** The reader's time zone in words ("India Standard Time"), as it's called on a date: the
 * window's times are typed and shown in it. */
function useTimeZoneName() {
  const locale = useLocale();
  return (local: string) => {
    const date = new Date(local);
    const parts = new Intl.DateTimeFormat(locale, { timeZoneName: "long" }).formatToParts(
      Number.isNaN(date.getTime()) ? new Date() : date,
    );
    return parts.find((part) => part.type === "timeZoneName")?.value ?? "UTC";
  };
}

/** What scheduling did: how many were scheduled and invited, then who was left out and why. */
function Outcome({
  result,
  invited,
  names,
  onDone,
}: {
  result: BulkResult;
  invited: boolean;
  names: Record<string, string>;
  onDone: () => void;
}) {
  const t = useTranslations("interviews.schedule");
  const sent = result.created.filter((item) => item.status === "invited").length;
  return (
    <div className="grid gap-4">
      <div role="status" className="flex items-start gap-3 rounded-xl bg-surface-muted p-4">
        <CircleCheck
          className={
            result.created.length > 0 ? "size-5 text-success" : "size-5 text-muted-foreground"
          }
          aria-hidden
        />
        <div className="grid gap-0.5">
          <p className="font-medium">{t("scheduled", { count: result.created.length })}</p>
          {invited && result.created.length > 0 ? (
            <p className="text-muted-foreground text-sm">{t("invited", { count: sent })}</p>
          ) : null}
        </div>
      </div>
      {result.skipped.length > 0 ? (
        <section
          className="grid gap-2"
          aria-label={t("skippedTitle", { count: result.skipped.length })}
        >
          <p className="text-sm">{t("skippedTitle", { count: result.skipped.length })}</p>
          <ul className="grid gap-1 text-sm">
            {result.skipped.map((item) => (
              <li key={item.application_id}>
                {t("skippedLine", {
                  name: names[item.application_id] ?? t("someone"),
                  reason: t(`skipped.${skippedCode(item.code)}`),
                })}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <div className="flex justify-end">
        <Button type="button" onClick={onDone}>
          {t("done")}
        </Button>
      </div>
    </div>
  );
}

const KNOWN = [
  "no-email",
  "already-assigned",
  "stage",
  "job-not-open",
  "template-unavailable",
  "application-not-found",
  "invalid-window",
  "window-past",
  "window-too-short",
  "window-too-long",
  "coding-too-long",
] as const;

/** The message key for a skip code; anything new reads as "couldn't be scheduled". */
function skippedCode(code: string): (typeof KNOWN)[number] | "other" {
  return (KNOWN as readonly string[]).includes(code) ? (code as (typeof KNOWN)[number]) : "other";
}
