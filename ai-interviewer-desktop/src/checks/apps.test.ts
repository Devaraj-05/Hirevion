import { describe, expect, it } from "vitest";
import type { AppsToClose } from "../native/commands";
import { appsVerdict, continueAnyway } from "./apps";

const app = (name: string) => ({ name, window_title: null, category: null });

describe("appsVerdict", () => {
  it("asks for a blocked app to be closed before anything else", () => {
    const apps: AppsToClose = {
      blocked: [app("ChatGPT.exe")],
      background: [app("AnyDesk.exe")],
      open: [app("chrome.exe")],
    };
    expect(appsVerdict(apps)).toBe("close");
  });

  it("asks for every other open app to be closed too (owner, 2026-12-02)", () => {
    expect(appsVerdict({ blocked: [], background: [], open: [app("chrome.exe")] })).toBe("close");
  });

  it("is clear with nothing open, or when the interview doesn't check apps", () => {
    expect(appsVerdict({ blocked: [], background: [], open: [] })).toBe("clear");
    expect(appsVerdict(null)).toBe("clear");
  });

  it("holds Start back for a blocked app running in the background too (owner, 2026-12-02)", () => {
    expect(appsVerdict({ blocked: [], background: [app("AnyDesk.exe")], open: [] })).toBe("close");
  });

  it("asks the candidate to close apps themselves when the look failed", () => {
    expect(appsVerdict("failed")).toBe("advise");
  });
});

describe("a test server's way past the apps check (C8-29)", () => {
  it("is offered only when the server allows open apps, and only while apps hold Start back", () => {
    expect(continueAnyway("close", "allow")).toBe(true);
    expect(continueAnyway("close", "close")).toBe(false);
    expect(continueAnyway("advise", "allow")).toBe(false);
    expect(continueAnyway("clear", "allow")).toBe(false);
  });
});
