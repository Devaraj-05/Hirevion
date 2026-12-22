import { describe, expect, it } from "vitest";
import { appRefused } from "./errors";

describe("a copy of the app the server won't begin with (ADR-0115)", () => {
  it("leads to the update page with what the server said", () => {
    const extra = { minimum_version: "2.0.0", download_url: "https://x.test/app" };
    expect(appRefused({ code: "app-outdated", extra })).toEqual({
      type: "app-refused",
      reason: "outdated",
      minimumVersion: "2.0.0",
      downloadUrl: "https://x.test/app",
    });
    expect(appRefused({ code: "app-not-verified", extra: { download_url: null } })).toEqual({
      type: "app-refused",
      reason: "not-verified",
      minimumVersion: null,
      downloadUrl: null,
    });
  });

  it("is no other failure", () => {
    expect(appRefused({ code: "network" })).toBeNull();
    expect(appRefused(new Error("app-outdated"))).toBeNull();
  });
});
