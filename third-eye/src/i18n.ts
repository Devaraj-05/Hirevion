/**
 * The phone page's words (PRD §102; ADR-0062): one pack per language in `src/i18n/`, the same
 * keys in each (a test checks), chosen from the phone's own languages.
 */
import enIN from "./i18n/en-IN.json";
import enUS from "./i18n/en-US.json";

export const LOCALES = ["en-IN", "en-US"] as const;
export type Locale = (typeof LOCALES)[number];
export type MessageKey = keyof typeof enIN;

const PACKS: Record<Locale, Record<MessageKey, string>> = { "en-IN": enIN, "en-US": enUS };
const DEFAULT_LOCALE: Locale = "en-IN";

/** The first of the phone's languages there is a pack for, matched exactly; en-IN when none
 * is (so a phone set only to `en-GB` or `en` reads en-IN). */
export function pickLocale(languages: readonly string[]): Locale {
  for (const language of languages) {
    const exact = LOCALES.find((locale) => locale.toLowerCase() === language.toLowerCase());
    if (exact) return exact;
  }
  return DEFAULT_LOCALE;
}

let current: Locale =
  typeof navigator === "undefined"
    ? DEFAULT_LOCALE
    : pickLocale(navigator.languages?.length ? navigator.languages : [navigator.language]);

export function setLocale(locale: Locale) {
  current = locale;
}

/** The message for `key` in the page's language, with `{name}` placeholders filled. */
export function t(key: MessageKey, params: Record<string, string | number> = {}): string {
  const text = PACKS[current][key] ?? PACKS[DEFAULT_LOCALE][key];
  return text.replace(/\{(\w+)\}/g, (match, name: string) =>
    name in params ? String(params[name]) : match,
  );
}
