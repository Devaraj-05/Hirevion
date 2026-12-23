"use client";

import { Badge } from "@hirevion/ui";
import { useLocale, useTranslations } from "next-intl";

/** "Hindi" for "hi", in the reader's language. */
export function useLanguageName(): (code: string) => string {
  const locale = useLocale();
  const t = useTranslations("candidates.language");
  return (code) => {
    if (code === "und") return t("another");
    try {
      return new Intl.DisplayNames([locale], { type: "language" }).of(code) ?? code;
    } catch {
      return code; // not a language code: shown as it is
    }
  };
}

/** Whether a resume was translated to be read (ADR-0136). One whose language couldn't be told
 * was read as it stands. */
export function translated(language: string | null | undefined): language is string {
  return Boolean(language) && language !== "en";
}

/** "In Hindi", for a resume that isn't in English; nothing for any other. */
export function LanguageBadge({ language }: { language: string | null | undefined }) {
  const t = useTranslations("candidates.language");
  const name = useLanguageName();
  return translated(language) ? (
    <Badge tone="info">{t("badge", { language: name(language) })}</Badge>
  ) : null;
}

export interface Quoted {
  quote?: string | null;
  /** The resume's own words, when the quote is their translation. */
  original?: string | null;
  translation_unsure?: boolean;
}

/** What the resume says: in English, with its own words under a translated line. */
export function ResumeQuote({
  item,
  language,
}: {
  item: Quoted;
  language?: string | null | undefined;
}) {
  const t = useTranslations("candidates.language");
  if (!item.quote) return null;
  return (
    <div className="grid gap-0.5 text-muted-foreground text-xs">
      <p>{t("quote", { quote: item.quote })}</p>
      {item.original ? (
        <p>
          {t("original")}{" "}
          <q lang={language ?? undefined} dir="auto">
            {item.original}
          </q>
        </p>
      ) : null}
      {item.translation_unsure ? <p className="text-warning">{t("unsure")}</p> : null}
    </div>
  );
}
