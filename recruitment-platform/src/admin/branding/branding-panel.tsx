"use client";

import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  type Branding,
  brandingKeys,
  contrastWithWhite,
  getBranding,
  removeLogo,
  saveBranding,
  uploadLogo,
} from "./api";

const MIN_CONTRAST = 4.5;
const MAX_LOGO_BYTES = 262_144;
const LOGO_TYPES = ["image/png", "image/jpeg", "image/webp"];
const LOGO_EXTENSIONS = /\.(png|jpe?g|jfif|webp)$/i;

/** Whether a picked file looks like an accepted logo. Some systems report no type at all, so
 * the name decides then; the API checks the bytes either way. */
export function acceptedLogo(file: { type: string; name: string }): boolean {
  return file.type ? LOGO_TYPES.includes(file.type) : LOGO_EXTENSIONS.test(file.name);
}

/**
 * Administration → Branding (D5-4b SP-22; ADR-0060): the name candidates see, the accent of
 * buttons in emails and on candidate pages (white text on it must reach 4.5:1), and the logo,
 * with a preview of an email as candidates will get it.
 */
export function BrandingPanel() {
  const branding = useQuery({ queryKey: brandingKeys.all, queryFn: getBranding });
  if (!branding.data) return <Skeleton className="h-96 w-full" />;
  return <BrandingForm branding={branding.data} />;
}

function BrandingForm({ branding }: { branding: Branding }) {
  const t = useTranslations("admin.branding");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(branding.display_name ?? "");
  const [accent, setAccent] = useState(branding.accent_color ?? "");
  useEffect(() => {
    setName(branding.display_name ?? "");
    setAccent(branding.accent_color ?? "");
  }, [branding.display_name, branding.accent_color]);
  const [fileProblem, setFileProblem] = useState<string | null>(null);

  const done = (saved: Branding, message: string) => {
    queryClient.setQueryData(brandingKeys.all, saved);
    toast.success(message, {});
  };
  const save = useMutation({
    mutationFn: () =>
      saveBranding({ display_name: name.trim() || null, accent_color: accent.trim() || null }),
    onSuccess: (saved) => done(saved, t("saved")),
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

  const effectiveAccent = accent.trim() || branding.default_accent_color;
  const ratio = contrastWithWhite(effectiveAccent);
  const accentProblem =
    accent.trim() === ""
      ? null
      : ratio === null
        ? t("accentFormat")
        : ratio < MIN_CONTRAST
          ? t("accentTooLight", { ratio: format.number(ratio, { maximumFractionDigits: 1 }) })
          : null;
  const shownName = name.trim() || branding.organization_name;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!accentProblem && name.trim().length <= 80) save.mutate();
  }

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
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]">
      <div className="grid content-start gap-6">
        <Card>
          <CardHeader>
            <CardTitle>{t("identityTitle")}</CardTitle>
            <p className="text-muted-foreground text-sm">{t("identityLead")}</p>
          </CardHeader>
          <CardContent>
            <form className="grid gap-4" onSubmit={submit}>
              <div className="grid gap-1">
                <Label htmlFor={`${id}-name`}>{t("displayName")}</Label>
                <Input
                  id={`${id}-name`}
                  value={name}
                  maxLength={80}
                  placeholder={branding.organization_name}
                  onChange={(event) => setName(event.target.value)}
                  aria-describedby={`${id}-name-hint`}
                />
                <span id={`${id}-name-hint`} className="text-muted-foreground text-xs">
                  {t("displayNameHint")}
                </span>
              </div>
              <div className="grid gap-1">
                <Label htmlFor={`${id}-accent`}>{t("accent")}</Label>
                <div className="flex items-center gap-2">
                  <input
                    type="color"
                    aria-label={t("accentPicker")}
                    value={ratio === null ? branding.default_accent_color : effectiveAccent}
                    onChange={(event) => setAccent(event.target.value)}
                    className="h-9 w-12 cursor-pointer rounded-md border border-input bg-surface"
                  />
                  <Input
                    id={`${id}-accent`}
                    value={accent}
                    placeholder={branding.default_accent_color}
                    onChange={(event) => setAccent(event.target.value)}
                    aria-invalid={accentProblem ? true : undefined}
                    aria-describedby={`${id}-accent-hint`}
                    className="w-32 font-mono"
                  />
                </div>
                <span
                  id={`${id}-accent-hint`}
                  className={
                    accentProblem ? "text-danger text-xs" : "text-muted-foreground text-xs"
                  }
                >
                  {accentProblem ??
                    t("accentHint", {
                      ratio: format.number(ratio ?? 0, { maximumFractionDigits: 1 }),
                    })}
                </span>
              </div>
              <div>
                <Button type="submit" disabled={Boolean(accentProblem) || save.isPending}>
                  {t("save")}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t("logoTitle")}</CardTitle>
            <p className="text-muted-foreground text-sm">{t("logoLead")}</p>
          </CardHeader>
          <CardContent className="grid gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <Label htmlFor={`${id}-logo`} className="sr-only">
                {t("logoFile")}
              </Label>
              <input
                id={`${id}-logo`}
                ref={fileInput}
                type="file"
                accept={LOGO_TYPES.join(",")}
                aria-describedby={`${id}-logo-hint`}
                onChange={(event) => pick(event.target.files?.[0])}
                className="text-sm file:mr-3 file:rounded-md file:border-0 file:bg-surface-sunken file:px-3 file:py-1.5 file:font-medium file:text-foreground"
              />
              {branding.logo_url ? (
                <Button variant="ghost" onClick={() => remove.mutate()} disabled={remove.isPending}>
                  {t("removeLogo")}
                </Button>
              ) : null}
            </div>
            <span
              id={`${id}-logo-hint`}
              role={fileProblem ? "alert" : undefined}
              className={fileProblem ? "text-danger text-xs" : "text-muted-foreground text-xs"}
            >
              {fileProblem ?? t("logoHint")}
            </span>
          </CardContent>
        </Card>
      </div>
      <Preview
        name={shownName}
        accent={
          accentProblem ? (branding.accent_color ?? branding.default_accent_color) : effectiveAccent
        }
        logoUrl={branding.logo_url}
      />
    </div>
  );
}

/** An email as candidates will get it, with the brand applied. */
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
    <section aria-labelledby="branding-preview" className="grid content-start gap-2">
      <h2 id="branding-preview" className="font-medium text-muted-foreground text-sm">
        {t("previewTitle")}
      </h2>
      <div
        className="rounded-lg border border-border bg-surface p-5 text-sm shadow-[var(--shadow-sm)]"
        style={{ borderTop: `4px solid ${accent}` }}
      >
        {logoUrl ? (
          // biome-ignore lint/performance/noImgElement: the organisation's own logo from the API, content-addressed; not an asset Next.js could optimise
          <img src={logoUrl} alt={name} className="mb-4 max-h-10 max-w-[12.5rem] object-contain" />
        ) : null}
        <p>{t("previewGreeting")}</p>
        <p className="mt-2 text-muted-foreground">{t("previewBody", { name })}</p>
        <span
          className="mt-4 inline-block rounded-md px-4 py-2 font-medium text-white"
          style={{ backgroundColor: accent }}
        >
          {t("previewButton")}
        </span>
        <p className="mt-5 text-muted-foreground text-xs">{t("previewFooter", { name })}</p>
      </div>
    </section>
  );
}
