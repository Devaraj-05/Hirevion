import { describe, expect, it } from "vitest";
import { pickLocale, setLocale, t } from "./i18n";
import enIN from "./i18n/en-IN.json";
import enUS from "./i18n/en-US.json";

describe("the phone page's language packs", () => {
  it("have the same keys", () => {
    expect(Object.keys(enUS).sort()).toEqual(Object.keys(enIN).sort());
  });

  it("follow the phone's languages, falling back to en-IN", () => {
    expect(pickLocale(["en-US", "en-IN"])).toBe("en-US");
    expect(pickLocale(["fr-FR", "en-in"])).toBe("en-IN");
    expect(pickLocale(["de-DE"])).toBe("en-IN");
  });

  it("fill placeholders", () => {
    setLocale("en-US");
    expect(t("placing.side", { distance: 1.5 })).toContain("about 1.5 m away");
    expect(t("details.seconds", { value: "2.0" })).toBe("2.0 s");
    setLocale("en-IN");
  });
});
