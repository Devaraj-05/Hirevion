import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { I18nProvider } from "../../i18n/i18n";
import { EyeStep } from "./eye-step";
import { ResultLine } from "./step";

const render = (children: ReactElement) =>
  renderToStaticMarkup(createElement(I18nProvider, { locale: "en-IN", children }));

describe("the preparation steps' words (ADR-0104)", () => {
  it("offers a way past the eye check and says the interview can still start", () => {
    const html = render(createElement(EyeStep, { interviewId: "iv-1", onDone: () => undefined }));
    expect(html).toContain("Skip for now");
    expect(html).toContain("You can start your interview however it goes");
    expect(html).not.toContain("can be done once");
  });

  it("writes each check's result beside its dot", () => {
    const html = render(
      createElement(ResultLine, { tone: "fail", label: "Camera", word: "Failed" }),
    );
    expect(html).toContain("Camera");
    expect(html).toContain("Failed");
  });
});
