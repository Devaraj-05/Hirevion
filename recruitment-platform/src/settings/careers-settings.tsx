"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Button, Input, Label, Textarea, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type ReactNode, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  type CareersSettings as Careers,
  careersKeys,
  getCareersSettings,
  saveCareersSettings,
} from "@/careers/admin-api";
import { fieldErrors } from "@/data/problems";
import { SwitchField } from "./fields";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

const SLUG = /^[a-z0-9](?!.*--)[a-z0-9-]{1,58}[a-z0-9]$/;

function wholeAddress(value: string): boolean {
  try {
    return new URL(value).protocol === "https:";
  } catch {
    return false;
  }
}

/** Settings > Careers page (audit Q104, ADR-0151): whether the organisation has a public page
 * with its open jobs, where it is and what it says, and links to put on its own website. */
export function CareersSettings() {
  const t = useTranslations("settings.careers");
  const settings = useQuery({ queryKey: careersKeys.settings, queryFn: getCareersSettings });
  return (
    <SettingsPage intro={t("lead")} query={settings}>
      {(value) => <Form settings={value} />}
    </SettingsPage>
  );
}

function Form({ settings }: { settings: Careers }) {
  const t = useTranslations("settings.careers");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [enabled, setEnabled] = useState(settings.enabled);
  const [slug, setSlug] = useState(settings.slug);
  const [intro, setIntro] = useState(settings.intro);
  const [privacy, setPrivacy] = useState(settings.privacy_url ?? "");
  const [refused, setRefused] = useState<Record<string, string>>({});
  const [tried, setTried] = useState(false);

  const wrong = {
    slug: SLUG.test(slug.trim()) ? undefined : t("slugInvalid"),
    privacy: !privacy.trim() || wholeAddress(privacy.trim()) ? undefined : t("urlInvalid"),
  };
  const save = useMutation({
    mutationFn: () =>
      saveCareersSettings({
        enabled,
        slug: slug.trim(),
        intro: intro.trim(),
        privacy_url: privacy.trim() || null,
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(careersKeys.settings, saved);
      setSlug(saved.slug);
      setIntro(saved.intro);
      setPrivacy(saved.privacy_url ?? "");
      setTried(false);
      toast.success(t("saved"), {});
    },
    onError: (error) => {
      const named = isApiProblem(error) ? fieldErrors(error) : {};
      if (Object.keys(named).length === 0) problems.show(error);
      else setRefused(named);
    },
  });
  const changed =
    enabled !== settings.enabled ||
    slug.trim() !== settings.slug ||
    intro.trim() !== settings.intro ||
    privacy.trim() !== (settings.privacy_url ?? "");

  return (
    <div className="grid gap-6">
      <form
        method="post"
        noValidate
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          setTried(true);
          setRefused({});
          if (changed && !wrong.slug && !wrong.privacy) save.mutate();
        }}
      >
        <SettingsSection title={t("pageTitle")}>
          <SwitchField
            label={t("enabled")}
            hint={t("enabledHint")}
            checked={enabled}
            onChange={setEnabled}
          />
          <TextField
            label={t("slug")}
            hint={t("slugHint")}
            error={refused.slug ?? (tried ? wrong.slug : undefined)}
          >
            {(props) => (
              <Input
                {...props}
                value={slug}
                maxLength={60}
                spellCheck={false}
                autoCapitalize="none"
                onChange={(event) => setSlug(event.target.value)}
                className="max-w-sm"
              />
            )}
          </TextField>
          <TextField label={t("intro")} hint={t("introHint")} error={refused.intro}>
            {(props) => (
              <Textarea
                {...props}
                value={intro}
                rows={6}
                maxLength={4000}
                onChange={(event) => setIntro(event.target.value)}
              />
            )}
          </TextField>
          <TextField
            label={t("privacy")}
            hint={t("privacyHint")}
            error={refused.privacy_url ?? (tried ? wrong.privacy : undefined)}
          >
            {(props) => (
              <Input
                {...props}
                type="url"
                value={privacy}
                maxLength={1000}
                placeholder="https://"
                onChange={(event) => setPrivacy(event.target.value)}
                className="max-w-lg"
              />
            )}
          </TextField>
        </SettingsSection>
        <SaveBar
          changed={changed}
          pending={save.isPending}
          problem={tried && Boolean(wrong.slug || wrong.privacy)}
        />
      </form>
      {settings.saved ? <Share settings={settings} /> : null}
    </div>
  );
}

/** The page's address, a link for the organisation's website, and its sitemap. */
function Share({ settings }: { settings: Careers }) {
  const t = useTranslations("settings.careers");
  const snippet = `<a href="${settings.url}">${t("snippetText")}</a>`;
  return (
    <SettingsSection
      title={t("shareTitle")}
      hint={settings.enabled ? t("shown", { count: settings.jobs_shown }) : t("off")}
    >
      <CopyLine label={t("link")} value={settings.url} />
      <CopyLine label={t("snippet")} value={snippet} hint={t("snippetHint")} />
      <CopyLine label={t("sitemap")} value={`${settings.url}/sitemap.xml`} />
      {settings.enabled ? (
        <div>
          <Button asChild variant="secondary">
            <a href={settings.url} target="_blank" rel="noopener">
              {t("open")}
            </a>
          </Button>
        </div>
      ) : null}
    </SettingsSection>
  );
}

function CopyLine({ label, value, hint }: { label: string; value: string; hint?: string }) {
  const t = useTranslations("settings.careers");
  const id = useId();
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(t("copied"), {});
    } catch {
      toast.error(t("copyFailed"), {});
    }
  }
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <div className="flex gap-2">
        <Input
          id={id}
          readOnly
          value={value}
          onFocus={(event) => event.target.select()}
          aria-describedby={hint ? `${id}-hint` : undefined}
          className="font-mono text-xs"
        />
        <Button
          variant="secondary"
          onClick={() => void copy()}
          aria-label={`${t("copy")}: ${label}`}
        >
          {t("copy")}
        </Button>
      </div>
      {hint ? (
        <p id={`${id}-hint`} className="text-muted-foreground text-xs">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

function TextField({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint: string;
  error: string | undefined;
  children: (props: {
    id: string;
    "aria-invalid": true | undefined;
    "aria-describedby": string;
  }) => ReactNode;
}) {
  const id = useId();
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": `${id}-note`,
      })}
      <p
        id={`${id}-note`}
        className={error ? "text-danger text-xs" : "text-muted-foreground text-xs"}
      >
        {error ?? hint}
      </p>
    </div>
  );
}
