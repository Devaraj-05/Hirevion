import { describe, expect, it } from "vitest";
import type { AppsToClose, Organization } from "../native/commands";
import { appList, displayName, supportContact } from "./app-list";

const app = (name: string, window_title: string | null = null, category: string | null = null) => ({
  name,
  window_title,
  category,
});

describe("displayName", () => {
  it("drops the .exe and keeps the app's own capitals", () => {
    expect(displayName("Slack.exe")).toBe("Slack");
    expect(displayName("ChatGPT.EXE")).toBe("ChatGPT");
    expect(displayName("obs64")).toBe("obs64");
  });
});

describe("appList (C8-42: every app that holds Start is named)", () => {
  it("lists blocked and other open apps together, so nothing says which are blocked", () => {
    const apps: AppsToClose = {
      blocked: [app("ChatGPT.exe", "ChatGPT", "ai_assistant")],
      background: [],
      open: [app("Slack.exe", "general | Acme")],
    };
    expect(appList(apps)).toEqual({
      windows: [
        { name: "ChatGPT", title: null },
        { name: "Slack", title: "general | Acme" },
      ],
      background: [],
    });
  });

  it("lists the windowless ones on their own, as running in the background", () => {
    const apps: AppsToClose = {
      blocked: [],
      background: [app("AnyDesk.exe", null, "remote_access")],
      open: [app("chrome.exe", "Inbox - Mail")],
    };
    expect(appList(apps).background).toEqual([{ name: "AnyDesk", title: null }]);
  });

  it("never exposes a rule's category", () => {
    const apps: AppsToClose = {
      blocked: [app("ChatGPT.exe", "ChatGPT", "ai_assistant")],
      background: [app("AnyDesk.exe", null, "remote_access")],
      open: [],
    };
    expect(JSON.stringify(appList(apps))).not.toMatch(/ai_assistant|remote_access|category/);
  });

  it("names each app once, sorted by name, and keeps the first title it has", () => {
    const apps: AppsToClose = {
      blocked: [],
      background: [app("Teams.exe")],
      open: [app("zoom.exe", "Zoom Meeting"), app("Teams.exe", null), app("teams.exe", "Chat")],
    };
    expect(appList(apps)).toEqual({
      windows: [
        { name: "Teams", title: "Chat" },
        { name: "zoom", title: "Zoom Meeting" },
      ],
      background: [],
    });
  });

  it("shortens a long window title and leaves out one that only repeats the name", () => {
    const long = "A".repeat(80);
    const apps: AppsToClose = {
      blocked: [],
      background: [],
      open: [app("Code.exe", long), app("Notepad.exe", "  "), app("OBS.exe", "obs")],
    };
    const [code, notepad, obs] = appList(apps).windows;
    expect(code?.title).toBe(`${"A".repeat(59)}…`);
    expect(notepad?.title).toBeNull();
    expect(obs?.title).toBeNull();
  });
});

describe("supportContact", () => {
  const org: Organization = {
    id: "o1",
    name: "Acme Talent Pvt Ltd",
    support_email: "talent@acme.example.test",
    brand: { name: "Acme Talent", accent_color: "#0066cc", logo_url: null },
  };

  it("names the company the candidate knows, with its support address", () => {
    expect(supportContact(org)).toEqual({
      company: "Acme Talent",
      email: "talent@acme.example.test",
    });
    expect(supportContact({ ...org, brand: null })?.company).toBe("Acme Talent Pvt Ltd");
  });

  it("is absent without an address", () => {
    expect(supportContact({ ...org, support_email: null })).toBeNull();
    expect(supportContact({ ...org, support_email: " " })).toBeNull();
    expect(supportContact(undefined)).toBeNull();
  });
});
