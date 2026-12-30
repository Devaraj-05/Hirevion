"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Input, Label, NativeSelect, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type ReactNode, useId, useMemo, useState } from "react";
import {
  type CandidateAccess,
  getCandidateAccess,
  getOrganization,
  type OrganizationProfile,
  saveCandidateAccess,
  updateOrganization,
} from "@/admin/api";
import { useAdminProblem } from "@/admin/problems";
import { keys } from "@/admin/queries";
import { fieldErrors } from "@/data/problems";
import { QueryFailed } from "@/data/query-failed";
import { SwitchField } from "./fields";
import { timeZoneOptions } from "./lib/time-zones";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

const LOCALES = ["en-IN", "en-US"] as const;

/** Settings > Organisation (PRD §9): its name, who candidates write to, its time zone and its
 * language, and how candidates sign in. The website and country aren't here: nothing uses them. */
export function OrganizationSettings() {
  const t = useTranslations("admin.organization");
  const profile = useQuery({ queryKey: keys.organization, queryFn: getOrganization });
  return (
    <SettingsPage intro={t("intro")} query={profile}>
      {(value) => (
        <>
          <ProfileForm profile={value} />
          <CandidateSignIn />
        </>
      )}
    </SettingsPage>
  );
}

type Draft = Pick<OrganizationProfile, "name" | "timezone" | "default_locale"> & {
  support_email: string;
};
const draftOf = (profile: OrganizationProfile): Draft => ({
  name: profile.name,
  timezone: profile.timezone,
  default_locale: profile.default_locale,
  support_email: profile.support_email ?? "",
});

function ProfileForm({ profile }: { profile: OrganizationProfile }) {
  const t = useTranslations("admin.organization");
  const common = useTranslations("admin.common");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [saved, setSaved] = useState(() => draftOf(profile));
  const [draft, setDraft] = useState(saved);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const zones = useMemo(
    () => timeZoneOptions(saved.timezone).map((zone) => ({ value: zone, label: zone })),
    [saved.timezone],
  );
  const changed = (Object.keys(saved) as (keyof Draft)[]).some((key) => draft[key] !== saved[key]);
  const save = useMutation({
    mutationFn: () =>
      updateOrganization({
        ...(draft.name !== saved.name ? { name: draft.name.trim() } : {}),
        ...(draft.timezone !== saved.timezone ? { timezone: draft.timezone } : {}),
        ...(draft.default_locale !== saved.default_locale
          ? { default_locale: draft.default_locale }
          : {}),
        ...(draft.support_email !== saved.support_email
          ? { support_email: draft.support_email.trim() || null }
          : {}),
      }),
    onSuccess: (next) => {
      queryClient.setQueryData(keys.organization, next);
      setSaved(draftOf(next));
      setDraft(draftOf(next));
      toast.success(t("saved"), {});
    },
    onError: (error) => {
      const placed = isApiProblem(error) ? fieldErrors(error) : {};
      const known = problems.message(error);
      setErrors(
        known ? Object.fromEntries(Object.keys(placed).map((name) => [name, known])) : placed,
      );
      if (Object.keys(placed).length === 0) problems.show(error);
    },
  });
  const set = (part: Partial<Draft>) => setDraft((now) => ({ ...now, ...part }));
  const field = (
    name: keyof Draft,
    label: string,
    hint: string | null,
    input: (props: { id: string; describedBy: string | undefined; invalid: boolean }) => ReactNode,
  ) => {
    const error = errors[name];
    const note = error ?? hint;
    return (
      <div className="grid max-w-md gap-1.5">
        <Label htmlFor={`${id}-${name}`}>{label}</Label>
        {input({
          id: `${id}-${name}`,
          describedBy: note ? `${id}-${name}-note` : undefined,
          invalid: Boolean(error),
        })}
        {note ? (
          <p
            id={`${id}-${name}-note`}
            className={error ? "text-danger text-xs" : "text-muted-foreground text-xs"}
          >
            {note}
          </p>
        ) : null}
      </div>
    );
  };
  return (
    <form
      method="post"
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        const missing = draft.name.trim() === "";
        setErrors(missing ? { name: t("nameRequired") } : {});
        if (changed && !missing) save.mutate();
      }}
    >
      <SettingsSection title={t("title")}>
        {field("name", t("name"), null, (at) => (
          <Input
            id={at.id}
            autoComplete="organization"
            maxLength={200}
            value={draft.name}
            aria-invalid={at.invalid || undefined}
            aria-describedby={at.describedBy}
            onChange={(event) => set({ name: event.target.value })}
          />
        ))}
        {field("support_email", t("supportEmail"), t("supportEmailHint"), (at) => (
          <Input
            id={at.id}
            type="email"
            autoComplete="email"
            maxLength={254}
            value={draft.support_email}
            aria-invalid={at.invalid || undefined}
            aria-describedby={at.describedBy}
            onChange={(event) => set({ support_email: event.target.value })}
          />
        ))}
        {field("timezone", t("timezone"), t("timezoneHint"), (at) => (
          <NativeSelect
            id={at.id}
            options={zones}
            value={draft.timezone}
            aria-describedby={at.describedBy}
            onChange={(event) => set({ timezone: event.target.value })}
          />
        ))}
        {field("default_locale", t("language"), t("languageHint"), (at) => (
          <NativeSelect
            id={at.id}
            options={LOCALES.map((value) => ({ value, label: common(`languages.${value}`) }))}
            value={draft.default_locale}
            aria-describedby={at.describedBy}
            onChange={(event) =>
              set({ default_locale: event.target.value as Draft["default_locale"] })
            }
          />
        ))}
      </SettingsSection>
      <SaveBar changed={changed} pending={save.isPending} />
    </form>
  );
}

/** Whether candidates confirm a new computer with an emailed code (SP-07c), and whether recruiters
 * may let them take an interview in a browser (ADR-0164). */
function CandidateSignIn() {
  const t = useTranslations("admin.organization.candidateAccess");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const settings = useQuery({ queryKey: keys.candidateAccess, queryFn: getCandidateAccess });
  const save = useMutation({
    mutationFn: (changes: Partial<CandidateAccess>) => saveCandidateAccess(changes),
    onSuccess: (next) => {
      queryClient.setQueryData(keys.candidateAccess, next);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  return (
    <SettingsSection title={t("title")}>
      {settings.data ? (
        <>
          <SwitchField
            label={t("newDeviceOtp")}
            hint={t("newDeviceOtpHint")}
            checked={settings.data.new_device_otp ?? true}
            disabled={save.isPending}
            onChange={(checked) => save.mutate({ new_device_otp: checked })}
          />
          <SwitchField
            label={t("browserInterviews")}
            hint={t("browserInterviewsHint")}
            checked={settings.data.browser_interviews ?? false}
            disabled={save.isPending}
            onChange={(checked) => save.mutate({ browser_interviews: checked })}
          />
        </>
      ) : settings.isError ? (
        <QueryFailed onRetry={() => void settings.refetch()} />
      ) : (
        <Skeleton className="h-10 w-full" />
      )}
    </SettingsSection>
  );
}
