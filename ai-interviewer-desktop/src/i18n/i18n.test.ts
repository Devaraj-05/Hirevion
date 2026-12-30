import { createTranslator } from "use-intl/core";
import { describe, expect, it } from "vitest";
import enIN from "./en-IN.json";
import enUS from "./en-US.json";
import hiIN from "./hi-IN.json";
import { interviewLocale, pickLocale } from "./i18n";

function keys(value: unknown, prefix = ""): string[] {
  if (typeof value !== "object" || value === null) return [prefix];
  return Object.entries(value).flatMap(([key, child]) =>
    keys(child, prefix ? `${prefix}.${key}` : key),
  );
}

function messages(value: unknown, prefix = ""): Map<string, string> {
  if (typeof value === "string") return new Map([[prefix, value]]);
  return new Map(
    Object.entries(value as object).flatMap(([key, child]) => [
      ...messages(child, prefix ? `${prefix}.${key}` : key),
    ]),
  );
}

/** What a message is filled with: `{name}`, `{count, plural, …}` and `<tag>`. */
const filledWith = (message: string) =>
  [...new Set(message.match(/\{[a-z]\w*(?=[,}])|<\w+>/g))].sort().join(" ");

/** Names, and lines that are only names and signs, stay as they are. */
const SAME_IN_HINDI = ["app.name", "app.wordmark", "checks.names.webview2", "interview.barTitle"];

describe("languages", () => {
  it("has every message in every catalogue", () => {
    expect(keys(enUS).sort()).toEqual(keys(enIN).sort());
    expect(keys(hiIN).sort()).toEqual(keys(enIN).sort());
  });

  it("has the whole app in Hindi, filled with the same things as the English", () => {
    const english = messages(enIN);
    for (const [key, hindi] of messages(hiIN)) {
      const written = /[\u0900-\u097f]/.test(hindi);
      expect(written, `${key} is in Hindi`).toBe(!SAME_IN_HINDI.includes(key));
      expect(filledWith(hindi), key).toBe(filledWith(english.get(key) ?? ""));
      // Hindi's own full stop; three dots are one character, as in English.
      expect(hindi, key).not.toMatch(/[\u0900-\u097f]\.(\s|$)|\.\.\./);
    }
  });

  it("reads every Hindi message without a mistake in its braces", () => {
    const failed: string[] = [];
    const t = createTranslator({
      locale: "hi-IN",
      messages: hiIN as Record<string, unknown>,
      onError: (error) => failed.push(error.message),
    }) as unknown as { markup: (key: string, values: Record<string, unknown>) => string };
    const values: Record<string, unknown> = {
      site: () => "x",
      address: (inside: string) => inside,
    };
    for (const message of messages(hiIN).values()) {
      for (const [, name] of message.matchAll(/\{(\w+)[,}]/g)) values[name as string] ??= 2;
    }
    for (const key of messages(hiIN).keys()) t.markup(key, values);
    expect(failed).toEqual([]);
  });

  it("speaks the interview's language, and otherwise the candidate's English", () => {
    expect(interviewLocale("hi", "en-US")).toBe("hi-IN");
    expect(interviewLocale("en", "en-US")).toBe("en-US");
    expect(interviewLocale(null, "en-IN")).toBe("en-IN");
  });

  it("picks the candidate's English, then Windows', and never Hindi because of Windows", () => {
    expect(pickLocale(["en-US"])).toBe("en-US");
    expect(pickLocale(["en-us", "en-IN"])).toBe("en-US");
    expect(pickLocale(["hi-IN", "en-IN"])).toBe("en-IN");
    expect(pickLocale(["fr-FR"])).toBe("en-IN");
  });
});
