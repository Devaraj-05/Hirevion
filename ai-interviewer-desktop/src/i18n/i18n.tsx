import { type ReactNode, useLayoutEffect } from "react";
import { IntlProvider } from "use-intl";
import enIN from "./en-IN.json";
import enUS from "./en-US.json";
import hiIN from "./hi-IN.json";

/**
 * The desktop app's languages: en-IN first, then en-US (PRD §102). The others are languages an
 * interview can be held in (ADR-0161): the app speaks one of them from the page before that
 * interview to its last page, and never because of the candidate's Windows.
 */
export const CATALOGUES = { "en-IN": enIN, "en-US": enUS, "hi-IN": hiIN } as const;
export type Locale = keyof typeof CATALOGUES;
export const DEFAULT_LOCALE: Locale = "en-IN";

/** The language to show an interview held in `language` (the briefing's code) in. English is
 * shown the way the candidate reads it already. */
export function interviewLocale(language: string | null, own: Locale): Locale {
  return language === "hi" ? "hi-IN" : own;
}

/** The candidate's language when known, else Windows', else en-IN. */
export function pickLocale(preferred: readonly string[]): Locale {
  for (const tag of preferred) {
    if (tag === "en-IN" || tag === "en-US") return tag;
    if (tag.toLowerCase().startsWith("en-us")) return "en-US";
  }
  return DEFAULT_LOCALE;
}

export function I18nProvider({ locale, children }: { locale: Locale; children: ReactNode }) {
  // For the screen reader's voice, and for the fonts and line heights (styles.css).
  useLayoutEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);
  return (
    <IntlProvider locale={locale} messages={CATALOGUES[locale]} timeZone={localTimeZone()}>
      {children}
    </IntlProvider>
  );
}

function localTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata";
}
