import { type ComponentProps, createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { I18nProvider } from "../i18n/i18n";
import { InterviewStage } from "./interview-stage";

// The emblem's gradient id; Node has no `CSS`.
vi.stubGlobal("CSS", { escape: (value: string) => value });

type Props = ComponentProps<typeof InterviewStage>;

const LONG = `First words. ${"Explain your choice in detail. ".repeat(30)}Last words?`;
const BASE: Props = {
  title: "Interview",
  connection: "connected",
  indicators: { camera: "ok", face: "ok", microphone: "ok", screen: "ok", phone: null },
  problems: [],
  remaining: 600,
  voice: "listening",
  question: { id: "q1", text: LONG },
  lines: [{ id: "1", speaker: "interviewer", text: "Take your time.", final: true }],
  workspaceKind: null,
  workspace: null,
  answerBox: null,
  camera: null,
  phone: undefined,
  phoneNote: "",
  interviewerAudio: null,
  microphone: null,
  notices: null,
  onEnd: () => undefined,
};

const render = (props: Partial<Props>) =>
  renderToStaticMarkup(
    createElement(I18nProvider, {
      locale: "en-IN",
      // biome-ignore lint/correctness/noChildrenProp: no JSX in a .ts test.
      children: createElement(InterviewStage, { ...BASE, ...props }),
    }),
  );
const count = (html: string, words: string) => html.split(words).length - 1;

describe("the interview stage, question first (ADR-0104)", () => {
  it("shows the whole question first, apart from the captions", () => {
    const html = render({});
    expect(html).toContain(LONG);
    expect(html.indexOf("question-pane")).toBeLessThan(html.indexOf("orb-stage"));
    expect(html).toContain("Take your time.");
  });

  it("shows the question once in every layout, over the workspace when there is one", () => {
    for (const workspaceKind of ["code", "notes"] as const) {
      const html = render({ workspaceKind, workspace: "the console" });
      expect(count(html, LONG)).toBe(1);
      expect(html.indexOf(LONG)).toBeLessThan(html.indexOf("the console"));
    }
  });

  it("keeps the interviewer, its captions and every notice while coding", () => {
    const html = render({
      workspaceKind: "code",
      workspace: "the console",
      connection: "reconnecting",
      problems: [{ key: "phone" }],
      notices: "Please stay in view.",
    });
    expect(html).not.toMatch(/<section[^>]* hidden/);
    expect(html).toContain("Take your time.");
    expect(html).toContain("Your connection dropped.");
    expect(html).toContain("Please stay in view.");
    expect(html).toContain("Unlock the phone");
  });

  it("says a problem in words in the bar, and what to do under it, not with icons", () => {
    const html = render({ problems: [{ key: "recording" }] });
    expect(html).toContain("Recording problem");
    expect(html).toContain("recorded properly");
    expect(html).not.toContain("top-bar-status");
    expect(render({ problems: [{ key: "recording" }, { key: "face" }] })).toContain("2 problems");
    expect(render({})).toContain("top-bar-status");
  });

  it("leaves the captions out in text mode, where nothing is spoken", () => {
    const html = render({ connection: "off", lines: [] });
    expect(html).toContain(LONG);
    expect(html).not.toContain("subtitles");
  });
});
