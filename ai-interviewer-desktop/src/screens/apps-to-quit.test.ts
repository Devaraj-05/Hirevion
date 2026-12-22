import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { I18nProvider } from "../i18n/i18n";
import type { AppsToClose } from "../native/commands";
import { AppsToQuit } from "./apps-to-quit";

const WINDOW = { name: "chrome.exe", window_title: "Inbox - Mail", category: null };
const HIDDEN = { name: "AnyDesk.exe", window_title: null, category: "remote_access" };

const render = (apps: AppsToClose, email: string | null = "help@acme.example.test") =>
  renderToStaticMarkup(
    createElement(I18nProvider, {
      locale: "en-IN",
      // biome-ignore lint/correctness/noChildrenProp: no JSX in a .ts test.
      children: createElement(AppsToQuit, { apps, support: { company: "Acme", email } }),
    }),
  );

describe("the apps that hold Start, for the candidate (ADR-0104)", () => {
  it("names both kinds and says how to quit each", () => {
    const html = render({ blocked: [], background: [HIDDEN], open: [WINDOW] });
    expect(html).toContain("Open windows");
    expect(html).toContain("chrome");
    expect(html).toContain("Inbox - Mail");
    expect(html).toContain("Running in the background");
    expect(html).toContain("AnyDesk");
    expect(html).toContain("Task Manager");
    expect(html).toContain("2 apps to close");
    expect(html).not.toContain("remote_access");
  });

  it("leaves out a kind that has no app", () => {
    const html = render({ blocked: [], background: [], open: [WINDOW] });
    expect(html).not.toContain("Running in the background");
  });

  it("gives the company's contact for an app that can't be stopped", () => {
    const apps = { blocked: [], background: [HIDDEN], open: [] };
    expect(render(apps)).toContain("help@acme.example.test");
    expect(render(apps, null)).toContain("Contact Acme");
  });
});
