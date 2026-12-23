import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/admin/webhooks/api";
import { renderAdmin } from "@/test/render";
import en from "../../messages/en-IN.json";
import { WebhooksSettings } from "./webhooks-settings";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/admin/webhooks/api", async (original) => ({
  ...(await original<typeof api>()),
  listWebhooks: vi.fn(),
  createWebhook: vi.fn(),
  updateWebhook: vi.fn(),
  removeWebhook: vi.fn(),
  changeWebhookSecret: vi.fn(),
  testWebhook: vi.fn(),
  listDeliveries: vi.fn(),
  sendAgain: vi.fn(),
}));

const EVENTS = ["candidate.created", "application.created", "interview.completed", "report.ready"];
const ROW: api.WebhookView = {
  id: "w1",
  name: "Payroll",
  url: "https://hooks.acme.example/in",
  events: ["report.ready"],
  enabled: true,
  stopped_at: null,
  stopped_because: null,
  failing_since: null,
  last_success_at: null,
  previous_secret_until: null,
  created_at: "2026-12-20T10:00:00Z",
};
const SENT: api.WebhookDelivery = {
  id: "d1",
  event_id: "e1",
  event: "report.ready",
  status: "failed",
  attempts: 8,
  response_status: 500,
  problem: "refused",
  took_ms: 40,
  created_at: "2026-12-21T10:00:00Z",
  last_attempt_at: "2026-12-22T10:00:00Z",
  next_attempt_at: null,
  sent_again: false,
  payload: { type: "report.ready", data: { interview_id: "i1" } },
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listWebhooks).mockResolvedValue({ items: [ROW], events: EVENTS });
  vi.mocked(api.listDeliveries).mockResolvedValue({ items: [SENT], next_cursor: null });
});

describe("Settings > Webhooks", () => {
  it("makes one with chosen events and shows its secret once", async () => {
    vi.mocked(api.listWebhooks).mockResolvedValue({ items: [], events: EVENTS });
    vi.mocked(api.createWebhook).mockResolvedValue({ webhook: ROW, secret: "whsec_abc" });
    renderAdmin(<WebhooksSettings />);
    expect(await screen.findByText("No webhooks yet")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "New webhook" }));
    const sheet = screen.getByRole("dialog", { name: "New webhook" });
    await userEvent.click(within(sheet).getByRole("button", { name: "Create webhook" }));
    for (const needed of [
      "Give the webhook a name.",
      "Give the whole address, starting with https://.",
      "Choose at least one.",
    ])
      expect(within(sheet).getByText(needed)).toBeVisible();
    expect(api.createWebhook).not.toHaveBeenCalled();
    await userEvent.type(within(sheet).getByLabelText("Name (which system listens)"), "Payroll");
    await userEvent.type(within(sheet).getByLabelText("Address"), ROW.url);
    await userEvent.click(within(sheet).getByRole("button", { name: "Choose all: Candidates" }));
    await userEvent.click(within(sheet).getByRole("checkbox", { name: /^A report can be read/ }));
    await userEvent.click(within(sheet).getByRole("checkbox", { name: /added to a job/ }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Create webhook" }));
    expect(await screen.findByText("whsec_abc")).toBeVisible();
    expect(vi.mocked(api.createWebhook).mock.calls[0]?.[0]).toEqual({
      name: "Payroll",
      url: ROW.url,
      events: ["candidate.created", "report.ready"],
    });
    await userEvent.click(
      screen.getAllByRole("button", { name: "I've stored it" })[0] as HTMLElement,
    );
    await waitFor(() => expect(screen.queryByText("whsec_abc")).toBeNull());
  });

  it("puts the server's refusal of an address beside the address", async () => {
    vi.mocked(api.updateWebhook).mockRejectedValue(
      new ApiProblem({
        type: "about:blank",
        title: "This address can't be found on the public internet",
        status: 422,
        code: "webhook-host",
        errors: [{ pointer: "#/url", detail: "x" }],
      }),
    );
    renderAdmin(<WebhooksSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Change Payroll" }));
    const sheet = screen.getByRole("dialog", { name: "Change Payroll" });
    await userEvent.click(within(sheet).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(within(sheet).getByLabelText("Address")).toHaveAccessibleDescription(
        /can't be found on the internet/,
      ),
    );
    expect(within(sheet).getByLabelText("Address")).toBeInvalid();
  });

  it("sends a test event and says what came of it", async () => {
    vi.mocked(api.testWebhook).mockResolvedValue({
      ...SENT,
      event: "webhook.test",
      attempts: 1,
      problem: "certificate",
      response_status: null,
    });
    renderAdmin(<WebhooksSettings />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Send a test event to Payroll" }),
    );
    expect(await screen.findByText(/The test event didn't arrive/)).toHaveTextContent(
      "The address's certificate isn't valid for it.",
    );
  });

  it("lists what was sent, and sends one again", async () => {
    vi.mocked(api.sendAgain).mockResolvedValue({ ...SENT, id: "d2", status: "waiting" });
    renderAdmin(<WebhooksSettings />);
    await userEvent.click(await screen.findByText("What was sent"));
    expect(
      await screen.findByText("Your system answered 500. We tried 8 times and gave up."),
    ).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: /^Send again: A report can be read/ }),
    );
    expect(vi.mocked(api.sendAgain).mock.calls[0]).toEqual(["w1", "d1"]);
    await userEvent.selectOptions(screen.getByLabelText("Show"), "Waiting");
    await waitFor(() => expect(api.listDeliveries).toHaveBeenLastCalledWith("w1", "waiting", null));
  });

  it("says why we turned one off, and turns it on again", async () => {
    vi.mocked(api.listWebhooks).mockResolvedValue({
      items: [
        {
          ...ROW,
          enabled: false,
          stopped_because: "failing",
          stopped_at: "2026-12-22T10:00:00Z",
        },
      ],
      events: EVENTS,
    });
    vi.mocked(api.updateWebhook).mockResolvedValue(ROW);
    renderAdmin(<WebhooksSettings />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/hadn't accepted anything/);
    await userEvent.click(screen.getByRole("button", { name: "Turn on Payroll" }));
    await waitFor(() => expect(api.updateWebhook).toHaveBeenCalledWith("w1", { enabled: true }));
  });

  it("makes a new secret, the old one kept for as long as chosen", async () => {
    vi.mocked(api.changeWebhookSecret).mockResolvedValue({ webhook: ROW, secret: "whsec_new" });
    renderAdmin(<WebhooksSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "New secret for Payroll" }));
    const dialog = screen.getByRole("dialog", { name: "New secret for Payroll" });
    await userEvent.selectOptions(
      within(dialog).getByLabelText("Keep the old secret"),
      "Stop it now: it has leaked",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Make a new secret" }));
    expect(await screen.findByText("whsec_new")).toBeVisible();
    expect(api.changeWebhookSecret).toHaveBeenCalledWith("w1", 0);
  });

  it("has words for every event and every trouble the API names", () => {
    const words = en.admin.webhooks;
    for (const event of EVENTS) expect(words.eventNames).toHaveProperty(event.replace(".", "_"));
    expect(Object.keys(words.problems).sort()).toEqual(
      [
        "address",
        "certificate",
        "connection",
        "gone",
        "redirect",
        "refused",
        "secret",
        "timeout",
      ].sort(),
    );
  });
});
