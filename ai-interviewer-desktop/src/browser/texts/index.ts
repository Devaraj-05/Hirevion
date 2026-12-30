import enIN from "./en-IN.json";
import enUS from "./en-US.json";
import hiIN from "./hi-IN.json";

/**
 * The browser build's words. `app` replaces what the shared screens say of the app or of Windows
 * (`vite.browser.config.ts` lays it over `src/i18n/*.json` when it builds); `page` is what only
 * this build says, read with `say`.
 */
const TEXTS = { "en-IN": enIN.page, "en-US": enUS.page, "hi-IN": hiIN.page } as const;

type Leaves<T, Prefix extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${Prefix}${K}` : Leaves<T[K], `${Prefix}${K}.`>;
}[keyof T & string];
export type TextKey = Leaves<typeof enIN.page>;

/** The language the screens speak now: they set it on the document (`I18nProvider`). */
function spoken(): keyof typeof TEXTS {
  const { lang } = globalThis.document?.documentElement ?? { lang: "" };
  return lang in TEXTS ? (lang as keyof typeof TEXTS) : "en-IN";
}

export function say(key: TextKey, values: Record<string, string | number> = {}): string {
  let found: unknown = TEXTS[spoken()];
  for (const part of key.split(".")) found = (found as Record<string, unknown> | undefined)?.[part];
  if (typeof found !== "string") return key;
  return found.replace(/\{(\w+)\}/g, (whole, name: string) => String(values[name] ?? whole));
}
