import { describe, expect, it } from "vitest";
import type { AppInfo } from "../native/commands";
import { canSend, LOG_MAX, problemReport, shownLog, WORDS_VERSION } from "./problem";

const APP = { version: "1.4.0", channel: "stable", os: "Windows 11 26200", arch: "x64" } as AppInfo;

describe("reporting a technical problem (ADR-0174)", () => {
  it("sends the text that was shown, and which words were agreed to", () => {
    const log = "09:00:00Z recording: screen-1 stopped";
    expect(problemReport(APP, "  The screen went black ", shownLog(log))).toEqual({
      agreed_to: WORDS_VERSION,
      client: "app",
      app_version: "1.4.0",
      os: "Windows 11 26200",
      note: "The screen went black",
      log,
    });
  });

  it("says when it was the browser version", () => {
    expect(problemReport({ ...APP, channel: "browser" }, "", "x").client).toBe("browser");
  });

  it("shows the end of a log that is too long, from the start of a line", () => {
    const log = Array.from({ length: 30_000 }, (_, n) => `line ${n}`).join("\n");
    const shown = shownLog(log);
    expect(shown.length).toBeLessThanOrEqual(LOG_MAX);
    expect(shown).toMatch(/^line \d+\n/);
    expect(shown.endsWith("line 29999")).toBe(true);
  });

  it("sends nothing without agreement, and nothing empty", () => {
    expect(canSend(false, "Help", "log")).toBe(false);
    expect(canSend(true, " ", "\n")).toBe(false);
    expect(canSend(true, "", "log")).toBe(true);
    expect(canSend(true, "Help", "")).toBe(true);
  });
});
