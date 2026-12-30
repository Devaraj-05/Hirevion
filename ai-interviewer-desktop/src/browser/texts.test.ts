import { afterEach, describe, expect, it, vi } from "vitest";
import enINApp from "../i18n/en-IN.json";
import enUSApp from "../i18n/en-US.json";
import hiINApp from "../i18n/hi-IN.json";
import { say } from "./texts";
import enIN from "./texts/en-IN.json";
import enUS from "./texts/en-US.json";
import hiIN from "./texts/hi-IN.json";

type Tree = { [key: string]: string | Tree };

function leaves(tree: Tree, at = ""): Record<string, string> {
  return Object.assign(
    {},
    ...Object.entries(tree).map(([key, value]) =>
      typeof value === "string" ? { [`${at}${key}`]: value } : leaves(value, `${at}${key}.`),
    ),
  );
}
const names = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();

const LANGUAGES = [
  ["en-IN", enIN, enINApp],
  ["en-US", enUS, enUSApp],
  ["hi-IN", hiIN, hiINApp],
] as const;

describe("the browser build's words", () => {
  it.each(LANGUAGES)("replace only texts the screens have, in %s", (_, words, app) => {
    const have = leaves(app as unknown as Tree);
    for (const [key, text] of Object.entries(leaves(words.app))) {
      expect(have, key).toHaveProperty([key]);
      expect(names(text), key).toEqual(names(have[key] ?? ""));
    }
  });

  it("are the same in every language", () => {
    const keys = Object.keys(leaves(enIN));
    for (const [, words] of LANGUAGES) expect(Object.keys(leaves(words))).toEqual(keys);
  });

  it.each(LANGUAGES)(
    "never send a browser's candidate to Windows or an app, in %s",
    (_, words, app) => {
      const shown = { ...leaves(app as unknown as Tree), ...leaves(words.app) };
      // These screens are never reached from a browser: updates, the running apps and the Windows
      // checks don't exist there. The last three are about another interview or other programs.
      const elsewhere =
        /^(update|prepare\.apps|checks\.names\.privacy|errors\.(app-update-required|browser-not-allowed)|interviews\.needsApp|signIn\.updateAvailable)/;
      const wrong = Object.entries(shown).filter(
        ([key, text]) => !elsewhere.test(key) && /Windows|\b(the|this|your) app\b/i.test(text),
      );
      expect(wrong).toEqual([]);
    },
  );
});

describe("say", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("speaks the language the screens speak", () => {
    const speaking = (lang: string) => vi.stubGlobal("document", { documentElement: { lang } });
    speaking("hi-IN");
    expect(say("share.button")).toBe(hiIN.page.share.button);
    speaking("fr");
    expect(say("upload.sending", { left: 3 })).toContain("3 left");
  });
});
