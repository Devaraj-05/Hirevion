import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import * as api from "./text-messages-api";
import { TextMessagesSettings } from "./text-messages-settings";

vi.mock("./text-messages-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./text-messages-api")>()),
  getTextSettings: vi.fn(),
  saveTextSettings: vi.fn(),
}));

const settings = (over: Partial<api.TextSettings> = {}): api.TextSettings => ({
  enabled: false,
  sms_provider: null,
  whatsapp_provider: null,
  config: {},
  templates: {},
  keys_present: [],
  missing: {},
  per_day: 500,
  company: "Acme",
  report_addresses: {
    twilio: "https://app.example/api/v1/texts/events/twilio/1",
    msg91: "https://app.example/api/v1/texts/events/msg91/1",
    meta: "https://app.example/api/v1/texts/events/meta/1",
  },
  msg91_header: "x-hirevion-secret",
  texts: [
    {
      purpose: "invitation",
      dlt: "Acme invites you to an interview for {#var#}.",
      msg91: "Acme invites you to an interview for ##VAR1##.",
      whatsapp: "Acme invites you to an interview for {{1}}.",
      goes_to: [],
    },
  ],
  month: { sent: 0, failed: 0, costs: [] },
  ...over,
});

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.getTextSettings).mockResolvedValue(settings());
});

describe("Settings > Text messages (ADR-0153)", () => {
  it("asks only for what the chosen provider needs, and sends a key once", async () => {
    const user = userEvent.setup();
    vi.mocked(api.saveTextSettings).mockImplementation(async (body) =>
      settings({
        sms_provider: body.sms_provider,
        config: { msg91_sender: "HRVION" },
        templates: body.templates,
        keys_present: ["msg91_auth_key"],
      }),
    );
    renderAdmin(<TextMessagesSettings />);
    expect(await screen.findByLabelText("SMS through")).toHaveValue("");
    expect(screen.queryByRole("heading", { name: "The texts" })).toBeNull();
    await user.selectOptions(screen.getByLabelText("SMS through"), "msg91");
    const msg91 = screen.getByRole("region", { name: "MSG91" });
    expect(msg91).toHaveTextContent("a header named x-hirevion-secret");
    expect(screen.queryByRole("region", { name: "Twilio" })).toBeNull();
    await user.type(within(msg91).getByLabelText("Sender (header)"), "HRVION");
    await user.type(within(msg91).getByLabelText("Auth Key"), "key-1");
    const text = screen.getByRole("listitem");
    expect(text).toHaveTextContent("Not approved yet");
    expect(text).toHaveTextContent("Acme invites you to an interview for {#var#}.");
    await user.type(within(text).getByLabelText("DLT template ID"), "1207160000000000001");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.saveTextSettings).toHaveBeenCalledOnce());
    expect(vi.mocked(api.saveTextSettings).mock.calls[0]?.[0]).toMatchObject({
      enabled: false,
      sms_provider: "msg91",
      whatsapp_provider: null,
      config: { msg91_sender: "HRVION" },
      keys: { msg91_auth_key: "key-1" },
      templates: { sms: { invitation: { dlt_id: "1207160000000000001" } } },
      per_day: 500,
    });
    // The key is gone from the page; it only says that there is one.
    await waitFor(() => expect(screen.getByLabelText("Auth Key")).toHaveValue(""));
    expect(screen.getByLabelText("Auth Key")).toHaveAccessibleDescription(
      "Saved. Leave it empty to keep it.",
    );
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  });

  it("puts a refusal on the field it is about", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getTextSettings).mockResolvedValue(settings({ sms_provider: "twilio" }));
    vi.mocked(api.saveTextSettings).mockRejectedValue(
      new ApiProblem({
        type: "urn:hirevion:problem:texts-incomplete",
        title: "Fill in what is missing before turning it on",
        status: 422,
        code: "texts-incomplete",
        errors: [
          {
            detail: "Fill in what is missing before turning it on",
            pointer: "#/twilio_account_sid",
          },
        ],
      }),
    );
    renderAdmin(<TextMessagesSettings />);
    await user.click(await screen.findByRole("switch", { name: /Send texts to candidates/ }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const sid = await screen.findByLabelText("Account SID");
    await waitFor(() => expect(sid).toBeInvalid());
    expect(sid).toHaveAccessibleDescription("Fill in what is missing before turning it on");
  });

  it("says what went out this month and what it cost", async () => {
    vi.mocked(api.getTextSettings).mockResolvedValue(
      settings({
        whatsapp_provider: "meta",
        month: { sent: 12, failed: 1, costs: [{ currency: "INR", amount: 9.6 }] },
      }),
    );
    renderAdmin(<TextMessagesSettings />);
    const cost = await screen.findByRole("region", { name: "Cost" });
    expect(cost).toHaveTextContent("This month: 12 texts sent, 1 failed. Cost: ₹9.60.");
    expect(within(cost).queryByLabelText("Price of one SMS")).toBeNull();
    expect(screen.queryByRole("region", { name: "India's registration (DLT)" })).toBeNull();
    expect(screen.getByRole("listitem")).toHaveTextContent("interview for {{1}}.");
  });
});
