"use client";

import { Button, Input, Label, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useRef, useState } from "react";
import {
  type Branding,
  brandingKeys,
  contrastWithWhite,
  getBranding,
  removeLogo,
  saveBranding,
  uploadLogo,
} from "@/admin/branding/api";
import { useAdminProblem } from "@/admin/problems";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

const MIN_CONTRAST = 4.5;
const MAX_LOGO_BYTES = 262_144;
const LOGO_TYPES = ["image/png", "image/jpeg", "image/webp"];
const LOGO_EXTENSIONS = /\.(png|jpe?g|jfif|webp)$/i;

/** Whether a picked file looks like an accepted logo. Some systems report no type at all, so
 * the name decides then; the API checks the bytes either way. */
export function acceptedLogo(file: { type: string; name: string }): boolean {
  return file.type ? LOGO_TYPES.includes(file.type) : LOGO_EXTENSIONS.test(file.name);
}

/** Settings > Branding (D5-4b SP-22; ADR-0060): the name candidates see, the accent of buttons in
 * emails and on candidate pages (white text on it must reach 4.5:1), and the logo, with a preview
 * of an email as candidates will get it. */
export function BrandingSettings() {
  const t = useTranslations("admin.branding");
  const branding = useQuery({ queryKey: brandingKeys.all, queryFn: getBranding });
  return (
    <SettingsPage intro={t("identityLead")} query={branding}>
      {(value) => <Form branding={value} />}
    </SettingsPage>
  );
}

function Form({ branding }: { branding: Branding }) {
  const t = useTranslations("admin.branding");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(branding.display_name ?? "");
  const [accent, setAccent] = useState(branding.accent_color ?? "");
  const [fileProblem, setFileProblem] = useState<string | null>(null);

  // The answer replaces what's saved; typed text that isn't saved yet stays (a logo saves alone).
  const done = (saved: Branding, message: string) => {
    queryClient.setQueryData(brandingKeys.all, saved);
    toast.success(message, {});
  };
  const save = useMutation({
    mutationFn: () =>
      saveBranding({ display_name: name.trim() || null, accent_color: accent.trim() || null }),
    onSuccess: (saved) => {
      setName(saved.display_name ?? "");
      setAccent(saved.accent_color ?? "");
      done(saved, t("saved"));
    },
    onError: problems.show,
  });
  const upload = useMutation({
    mutationFn: (file: File) => uploadLogo(file),
    onSuccess: (saved) => done(saved, t("logoSaved")),
    onError: problems.show,
  });
  const remove = useMutation({
    mutationFn: () => removeLogo(),
    onSuccess: (saved) => done(saved, t("logoRemoved")),
    onError: problems.show,
  });

  const changed =
    name.trim() !== (branding.display_name ?? "") ||
    accent.trim() !== (branding.accent_color ?? "");
  const effective = accent.trim() || branding.default_accent_color;
  const ratio = contrastWithWhite(effective);
  const shownRatio = format.number(ratio ?? 0, { maximumFractionDigits: 1 });
  const accentProblem =
    accent.trim() === ""
      ? null
      : ratio === null
        ? t("accentFormat")
        : ratio < MIN_CONTRAST
          ? t("accentTooLight", { ratio: shownRatio })
          : null;

  function pick(file: File | undefined) {
    if (!file) return;
    if (!acceptedLogo(file)) setFileProblem(t("logoType"));
    else if (file.size > MAX_LOGO_BYTES) setFileProblem(t("logoTooLarge"));
    else {
      setFileProblem(null);
      upload.mutate(file);
    }
    if (fileInput.current) fileInput.current.value = "";
  }

  return (
    <div className="grid grid-cols-1 gap-6">
      <form
        method="post"
        noValidate
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (changed && !accentProblem) save.mutate();
        }}
      >
        <SettingsSection title={t("identityTitle")}>
          <div className="grid max-w-md gap-1.5">
            <Label htmlFor={`${id}-name`}>{t("displayName")}</Label>
            <Input
              id={`${id}-name`}
              value={name}
              maxLength={80}
              placeholder={branding.organization_name}
              onChange={(event) => setName(event.target.value)}
              aria-describedby={`${id}-name-hint`}
            />
            <p id={`${id}-name-hint`} className="text-muted-foreground text-xs">
              {t("displayNameHint")}
            </p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-accent`}>{t("accent")}</Label>
            <div className="flex items-center gap-2">
              <input
                type="color"
                aria-label={t("accentPicker")}
                value={ratio === null ? branding.default_accent_color : effective}
                onChange={(event) => setAccent(event.target.value)}
                className="h-9 w-12 cursor-pointer rounded-md border border-input bg-surface"
              />
              <Input
                id={`${id}-accent`}
                value={accent}
                maxLength={7}
                placeholder={branding.default_accent_color}
                onChange={(event) => setAccent(event.target.value)}
                aria-invalid={accentProblem ? true : undefined}
                aria-describedby={`${id}-accent-hint`}
                className="w-32 font-mono"
              />
            </div>
            <p
              id={`${id}-accent-hint`}
              className={accentProblem ? "text-danger text-xs" : "text-muted-foreground text-xs"}
            >
              {accentProblem ?? t("accentHint", { ratio: shownRatio })}
            </p>
          </div>
        </SettingsSection>
        <SaveBar changed={changed} pending={save.isPending} problem={Boolean(accentProblem)} />
      </form>
      <SettingsSection title={t("logoTitle")} hint={t("logoLead")}>
        <div className="flex flex-wrap items-center gap-3">
          <Label htmlFor={`${id}-logo`} className="sr-only">
            {t("logoFile")}
          </Label>
          <input
            id={`${id}-logo`}
            ref={fileInput}
            type="file"
            accept={LOGO_TYPES.join(",")}
            disabled={upload.isPending}
            aria-describedby={`${id}-logo-hint`}
            onChange={(event) => pick(event.target.files?.[0])}
            className="max-w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-surface-sunken file:px-3 file:py-1.5 file:font-medium file:text-foreground"
          />
          {branding.logo_url ? (
            <Button variant="ghost" onClick={() => remove.mutate()} disabled={remove.isPending}>
              {t("removeLogo")}
            </Button>
          ) : null}
        </div>
        <p
          id={`${id}-logo-hint`}
          role={fileProblem ? "alert" : undefined}
          className={fileProblem ? "text-danger text-xs" : "text-muted-foreground text-xs"}
        >
          {fileProblem ?? t("logoHint")}
        </p>
      </SettingsSection>
      <Preview
        name={name.trim() || branding.organization_name}
        accent={
          accentProblem ? (branding.accent_color ?? branding.default_accent_color) : effective
        }
        logoUrl={branding.logo_url}
      />
    </div>
  );
}

/** An email as candidates will get it, with the brand applied. It's on white whatever the theme:
 * that is how the email is. */
function Preview({
  name,
  accent,
  logoUrl,
}: {
  name: string;
  accent: string;
  logoUrl: string | null;
}) {
  const t = useTranslations("admin.branding");
  return (
    <SettingsSection title={t("previewTitle")}>
      <div
        className="max-w-md rounded-lg border border-border bg-white p-5 text-neutral-900 text-sm"
        style={{ borderTop: `4px solid ${accent}` }}
      >
        {logoUrl ? (
          // biome-ignore lint/performance/noImgElement: the organisation's own logo from the API, content-addressed; not an asset Next.js could optimise
          <img src={logoUrl} alt={name} className="mb-4 max-h-10 max-w-[12.5rem] object-contain" />
        ) : null}
        <p>{t("previewGreeting")}</p>
        <p className="mt-2">{t("previewBody", { name })}</p>
        <span
          className="mt-4 inline-block rounded-md px-4 py-2 font-medium text-white"
          style={{ backgroundColor: accent }}
        >
          {t("previewButton")}
        </span>
        <p className="mt-5 text-neutral-600 text-xs">{t("previewFooter", { name })}</p>
      </div>
    </SettingsSection>
  );
}
