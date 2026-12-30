"use client";

import { Checkbox, Input, Label, NativeSelect, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { type FormEvent, useId, useMemo, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { SwitchField } from "@/settings/fields";
import { SaveBar } from "@/settings/save-bar";
import { SettingsPage } from "@/settings/settings-page";
import { SettingsSection } from "@/settings/settings-section";
import { timeZones, zoneLabel } from "@/ui/zones";
import {
  type EmailChoice,
  getNotificationSettings,
  type NotificationSettings,
  type NotificationSettingsBody,
  notificationKeys,
  saveNotificationSettings,
} from "./api";

const EMAILS: readonly EmailChoice[] = ["now", "daily", "off"];
const USUAL_QUIET = { start: 21 * 60, end: 8 * 60 };
const ORGANIZATION = "";

/** Minutes after midnight, as a time field holds them. */
export const toClock = (minutes: number): string =>
  `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;

/** And back; null for a time that isn't whole yet. */
export function fromClock(value: string): number | null {
  const found = /^([01]\d|2[0-3]):([0-5]\d)/.exec(value);
  return found ? Number(found[1]) * 60 + Number(found[2]) : null;
}

/** How the reader is told of each thing: in the app, by email at once or once a day; and when
 * emails may come. It is theirs alone. */
export function NotificationSettingsPage() {
  const t = useTranslations("notifications.preferences");
  const settings = useQuery({
    queryKey: notificationKeys.settings,
    queryFn: getNotificationSettings,
  });
  return (
    <SettingsPage intro={t("intro")} query={settings}>
      {(value) => <Preferences key={JSON.stringify(value)} value={value} />}
    </SettingsPage>
  );
}

const bodyOf = (value: NotificationSettings): NotificationSettingsBody => ({
  choices: value.choices,
  timezone: value.timezone ?? null,
  quiet_hours: value.quiet_hours,
  daily_at: value.daily_at,
});

function Preferences({ value }: { value: NotificationSettings }) {
  const t = useTranslations("notifications.preferences");
  const kinds = useTranslations("notifications.kinds");
  const locale = useLocale();
  const id = useId();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [form, setForm] = useState(() => bodyOf(value));
  const zones = useMemo(() => {
    const now = new Date();
    return timeZones(value.timezone ?? value.used_timezone).map((zone) => ({
      value: zone,
      label: zoneLabel(zone, now, locale),
    }));
  }, [value.timezone, value.used_timezone, locale]);
  const save = useMutation({
    mutationFn: saveNotificationSettings,
    onSuccess: (saved) => {
      queryClient.setQueryData(notificationKeys.settings, saved);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  const quiet = form.quiet_hours;
  const sameTime = quiet !== null && quiet.start === quiet.end;
  const choose = (index: number, change: Partial<{ in_app: boolean; email: EmailChoice }>) =>
    setForm((was) => ({
      ...was,
      choices: was.choices.map((one, at) => (at === index ? { ...one, ...change } : one)),
    }));

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!sameTime) save.mutate(form);
  }

  return (
    <form onSubmit={submit} className="grid gap-6" noValidate>
      <SettingsSection title={t("whatTitle")} hint={t("whatHint")}>
        <table className="w-full text-sm">
          <caption className="sr-only">{t("caption")}</caption>
          <thead>
            <tr className="border-separator border-b text-left text-muted-foreground text-xs">
              <th scope="col" className="py-2 pr-3 font-medium">
                {t("what")}
              </th>
              <th scope="col" className="px-3 py-2 text-center font-medium">
                {t("inApp")}
              </th>
              <th scope="col" className="w-44 py-2 pl-3 font-medium">
                {t("email")}
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-separator">
            {form.choices.map((one, index) => {
              const what = kinds(one.kind);
              return (
                <tr key={one.kind}>
                  <th scope="row" className="py-2.5 pr-3 text-left font-normal">
                    {what}
                    {value.urgent.includes(one.kind) ? (
                      <span className="block text-muted-foreground text-xs">{t("anyHour")}</span>
                    ) : null}
                  </th>
                  <td className="px-3 py-2.5 text-center">
                    <Checkbox
                      aria-label={t("inAppFor", { what })}
                      checked={one.in_app}
                      onCheckedChange={(checked) => choose(index, { in_app: checked === true })}
                    />
                  </td>
                  <td className="py-2.5 pl-3">
                    <NativeSelect
                      aria-label={t("emailFor", { what })}
                      value={one.email}
                      onChange={(event) =>
                        choose(index, { email: event.target.value as EmailChoice })
                      }
                      options={EMAILS.map((email) => ({
                        value: email,
                        label: t(`emails.${email}`),
                      }))}
                    />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </SettingsSection>
      <SettingsSection title={t("whenTitle")}>
        <SwitchField
          label={t("quiet")}
          hint={t("quietHint")}
          checked={quiet !== null}
          onChange={(on) => setForm((was) => ({ ...was, quiet_hours: on ? USUAL_QUIET : null }))}
        />
        {quiet ? (
          <div className="grid gap-1.5">
            <div className="flex flex-wrap gap-4">
              {(["start", "end"] as const).map((side) => (
                <div key={side} className="grid gap-1.5">
                  <Label htmlFor={`${id}-${side}`}>{t(side === "start" ? "from" : "until")}</Label>
                  <Input
                    id={`${id}-${side}`}
                    type="time"
                    className="w-32"
                    value={toClock(quiet[side])}
                    aria-invalid={sameTime || undefined}
                    aria-describedby={sameTime ? `${id}-same` : undefined}
                    onChange={(event) => {
                      const minutes = fromClock(event.target.value);
                      if (minutes === null) return;
                      setForm((was) => ({ ...was, quiet_hours: { ...quiet, [side]: minutes } }));
                    }}
                  />
                </div>
              ))}
            </div>
            {sameTime ? (
              <p id={`${id}-same`} role="alert" className="text-danger text-xs">
                {t("sameTime")}
              </p>
            ) : null}
          </div>
        ) : null}
        <div className="grid justify-items-start gap-1.5">
          <Label htmlFor={`${id}-daily`}>{t("dailyAt")}</Label>
          <Input
            id={`${id}-daily`}
            type="time"
            className="w-32"
            value={toClock(form.daily_at)}
            onChange={(event) => {
              const minutes = fromClock(event.target.value);
              if (minutes !== null) setForm((was) => ({ ...was, daily_at: minutes }));
            }}
          />
        </div>
        <div className="grid max-w-md gap-1.5">
          <Label htmlFor={`${id}-zone`}>{t("zone")}</Label>
          <NativeSelect
            id={`${id}-zone`}
            value={form.timezone ?? ORGANIZATION}
            onChange={(event) =>
              setForm((was) => ({ ...was, timezone: event.target.value || null }))
            }
            options={[
              {
                value: ORGANIZATION,
                label: value.timezone
                  ? t("organizationZoneUnknown")
                  : t("organizationZone", {
                      zone: zoneLabel(value.used_timezone, new Date(), locale),
                    }),
              },
              ...zones,
            ]}
          />
        </div>
      </SettingsSection>
      <SaveBar
        changed={JSON.stringify(form) !== JSON.stringify(bodyOf(value))}
        pending={save.isPending}
        problem={sameTime}
      />
    </form>
  );
}
