import { describe, expect, it } from "vitest";
import { clockRange, momentAt, timeZones, zoneLabel } from "./zones";

describe("time zones", () => {
  it("lists a zone once, by its current name", () => {
    const zones = timeZones("Asia/Kolkata");
    expect(zones.filter((zone) => zone === "Asia/Kolkata")).toHaveLength(1);
    expect(zones).not.toContain("Asia/Calcutta");
    expect(zones).toContain("UTC");
  });

  it("names the place first, then where it is and its offset on that day", () => {
    expect(zoneLabel("Asia/Kolkata", new Date("2026-12-23T00:00:00Z"), "en-IN")).toBe(
      "Kolkata (Asia, GMT+5:30)",
    );
    expect(zoneLabel("America/New_York", new Date("2026-07-01T00:00:00Z"), "en-US")).toBe(
      "New York (America, GMT-4)",
    );
  });

  it("writes a time's hours without its dates, also across midnight", () => {
    const at = (iso: string) => new Date(iso);
    // With ordinary spaces, as the server and every browser must agree on them.
    expect(
      clockRange(at("2026-12-24T06:30Z"), at("2026-12-24T07:15Z"), "en-IN", "Asia/Kolkata"),
    ).toBe("12:00 – 12:45 pm");
    expect(
      clockRange(at("2026-12-24T18:15Z"), at("2026-12-24T19:00Z"), "en-IN", "Asia/Kolkata"),
    ).toBe("11:45 pm – 12:30 am");
  });

  it("reads a clock's time in the zone it hangs in, wherever the reader is", () => {
    expect(momentAt("2026-12-28T18:00", "Asia/Kolkata").toISOString()).toBe(
      "2026-12-28T12:30:00.000Z",
    );
    expect(momentAt("2026-12-28T18:00", "America/New_York").toISOString()).toBe(
      "2026-12-28T23:00:00.000Z",
    );
    // The same zone in summer, and a time a few hours after its clocks went forward.
    expect(momentAt("2026-07-01T18:00", "America/New_York").toISOString()).toBe(
      "2026-07-01T22:00:00.000Z",
    );
    expect(momentAt("2026-03-08T04:00", "America/New_York").toISOString()).toBe(
      "2026-03-08T08:00:00.000Z",
    );
  });
});
