import { describe, expect, it } from "vitest";
import type { AppsToClose } from "../native/commands";
import { appName, appsVerdict, continueAnyway, holdingStart } from "./apps";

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

describe("the names of the apps that hold Start (owner, 2026-12-18; ADR-0104)", () => {
  const found: AppsToClose = {
    blocked: [
      { name: "ChatGPT.exe", window_title: "ChatGPT", category: "ai_assistant" },
      { name: "Notion.exe", window_title: "Notes - Notion", category: "notes" },
    ],
    background: [{ name: "AnyDesk.exe", window_title: null, category: "remote_access" }],
    open: [{ name: "chrome.exe", window_title: "Inbox - Mail", category: null }],
  };

  it("names every app that blocks, the windowless ones apart", () => {
    const names = holdingStart(found);
    expect(names.windows.map((one) => one.name)).toEqual(["ChatGPT", "chrome", "Notion"]);
    expect(names.background.map((one) => one.name)).toEqual(["AnyDesk"]);
  });

  it("never says which open windows the policy blocks: no category, one list by name", () => {
    expect(JSON.stringify(holdingStart(found))).not.toMatch(/ai_assistant|remote_access|blocked/);
  });

  it("adds a window's title only when it says more than the name", () => {
    expect(holdingStart(found).windows.map((one) => one.title)).toEqual([
      null,
      "Inbox - Mail",
      "Notes - Notion",
    ]);
  });

  it("names nothing when nothing was found, or the look failed", () => {
    expect(holdingStart(null)).toEqual({ windows: [], background: [] });
    expect(holdingStart("failed")).toEqual({ windows: [], background: [] });
  });

  it("drops the .exe", () => {
    expect(appName("Teams.EXE")).toBe("Teams");
    expect(appName("notepad")).toBe("notepad");
  });
});
