import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { agreeToTexts, confirmTexts, stopTexts, type TextAgreement } from "./api";
import { TextMessages } from "./text-messages";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  agreeToTexts: vi.fn(),
  confirmTexts: vi.fn(),
  stopTexts: vi.fn(),
}));

const OFFERED: TextAgreement = {
  channel: "sms",
  offered: true,
  wording: "Acme may send text messages (SMS) about my interviews to this number.",
  agreed: false,
  number: null,
  agreed_at: null,
  agreed_wording: null,
  stopped_at: null,
  code_sent_to: null,
};
const WAITS: TextAgreement = { ...OFFERED, code_sent_to: "+91 •••• 3210" };
const AGREED: TextAgreement = {
  ...OFFERED,
  agreed: true,
  number: "+91 •••• 3210",
  agreed_at: "2026-12-23T06:30:00Z",
};

beforeEach(() => {
  vi.resetAllMocks();
});

describe("texts about a candidate's interviews", () => {
  it("sends nothing before they agree, and proves the number with a code", async () => {
    const user = userEvent.setup();
    vi.mocked(agreeToTexts).mockResolvedValue({ ok: true, channels: [WAITS] });
    vi.mocked(confirmTexts)
      .mockResolvedValueOnce({ ok: false, reason: "wrong" })
      .mockResolvedValue({ ok: true, channels: [AGREED] });
    renderWithIntl(<TextMessages channels={[OFFERED]} />);
    const agree = screen.getByRole("checkbox", { name: OFFERED.wording });
    expect(agree).not.toBeChecked();
    await user.type(screen.getByLabelText("Your mobile number"), "98765 43210");
    await user.click(screen.getByRole("button", { name: "Send me a code" }));
    expect(agreeToTexts).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Tick the box if you agree.");
    await user.click(agree);
    await user.click(screen.getByRole("button", { name: "Send me a code" }));
    expect(agreeToTexts).toHaveBeenCalledWith("sms", "98765 43210");
    const code = await screen.findByLabelText("The code we sent to +91 •••• 3210");
    await user.type(code, "111 111");
    await user.click(screen.getByRole("button", { name: "Turn on texts" }));
    expect(confirmTexts).toHaveBeenCalledWith("sms", "111111");
    expect(await screen.findByRole("alert")).toHaveTextContent("This isn't the code we sent.");
    await user.clear(code);
    await user.type(code, "123456");
    await user.click(screen.getByRole("button", { name: "Turn on texts" }));
    expect(await screen.findByText("Texts go to +91 •••• 3210.")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Done.");
  });

  it("stops at one press", async () => {
    vi.mocked(stopTexts).mockResolvedValue({ ok: true, channels: [OFFERED] });
    renderWithIntl(<TextMessages channels={[AGREED]} />);
    await userEvent.click(screen.getByRole("button", { name: "Stop them" }));
    expect(stopTexts).toHaveBeenCalledWith("sms");
    expect(await screen.findByRole("status")).toHaveTextContent("You get no more texts.");
    expect(screen.getByLabelText("Your mobile number")).toHaveValue("");
  });

  it("lets them change the number while a code is waited for", async () => {
    renderWithIntl(<TextMessages channels={[WAITS]} />);
    await userEvent.click(screen.getByRole("button", { name: /Use another number/ }));
    expect(screen.getByLabelText("Your mobile number")).toBeVisible();
  });
});
