import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { CandidateEmails } from "./candidate-emails";
import { ComposeDialog } from "./compose-dialog";
import { DecisionDialog } from "./decision-dialog";
import { sendAt, timeMissing, tomorrowMorning } from "./draft";
import { unknownFields } from "./email-editor";
import { EmailTexts } from "./email-texts";
import { JobMessages } from "./job-messages";
import { answerMessages, batchOf, previewOf, TEMPLATES } from "./test-data";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  listTemplates: vi.fn(),
  createTemplate: vi.fn(),
  updateTemplate: vi.fn(),
  archiveTemplate: vi.fn(),
  listTemplateVersions: vi.fn(),
  previewMessage: vi.fn(),
  sendMessage: vi.fn(),
  getMessage: vi.fn(),
  cancelMessage: vi.fn(),
  listJobMessages: vi.fn(),
  getNotTold: vi.fn(),
  getCandidateEmails: vi.fn(),
  getCandidateTexts: vi.fn(),
  getDomainProtection: vi.fn(),
  changeAddress: vi.fn(),
  retryAddress: vi.fn(),
}));

const problem = (code: string) =>
  new ApiProblem({ type: "about:blank", status: 409, code, title: `English: ${code}` });
const NOBODY = { count: 0, application_ids: [] };

beforeEach(() => {
  vi.resetAllMocks();
  answerMessages([
    { application_id: "a-1", name: "Asha Rao" },
    { application_id: "a-2", name: "Ravi Kumar" },
    { application_id: "a-3", name: "Meera Iyer", email: null, skip: "no_address" },
  ]);
  vi.mocked(api.getMessage).mockImplementation(async (id) => batchOf([{ status: "sent" }], { id }));
  vi.mocked(api.getDomainProtection).mockResolvedValue({ domain: "acme.in", protected: true });
  vi.mocked(api.getCandidateTexts).mockResolvedValue({ agreed: [], items: [] });
});

describe("the time an email goes out", () => {
  const now = new Date(2026, 11, 23, 22, 15);
  it("is tomorrow at ten, or the time chosen, never one that has passed", () => {
    expect(tomorrowMorning(now)).toEqual(new Date(2026, 11, 24, 10, 0));
    expect(tomorrowMorning(new Date(2026, 11, 31, 9))).toEqual(new Date(2027, 0, 1, 10, 0));
    expect(sendAt({ when: "now", at: "2026-12-30T10:00" }, now)).toBeNull();
    expect(sendAt({ when: "chosen", at: "2026-12-30T10:00" }, now)).toBe(
      new Date(2026, 11, 30, 10).toISOString(),
    );
    const draft = { purpose: "general", choice: "", templateId: null, subject: "", body: "" };
    for (const [at, missing] of [
      ["", true],
      ["2026-12-23T22:00", true],
      ["2026-12-23T22:30", false],
    ] as const) {
      expect(timeMissing({ ...draft, purpose: "general", when: "chosen", at }, now)).toBe(missing);
    }
  });
});

describe("fields in a text", () => {
  it("names those that don't exist once each", () => {
    expect(unknownFields("{{name}} {{ job }} {{salary}} {{salary}} {{}}", ["name", "job"])).toEqual(
      ["salary", ""],
    );
  });
});

describe("a domain that isn't protected", () => {
  it("is mentioned before an email to many, and not for one person", async () => {
    vi.mocked(api.getDomainProtection).mockResolvedValue({ domain: "acme.in", protected: false });
    const { unmount } = renderAdmin(
      <ComposeDialog applicationIds={["a-1", "a-2"]} onClose={vi.fn()} />,
    );
    expect(await screen.findByRole("note")).toHaveTextContent("acme.in isn't set up to prove");
    unmount();
    renderAdmin(<ComposeDialog applicationIds={["a-1"]} onClose={vi.fn()} />);
    await screen.findByLabelText("Text");
    expect(screen.queryByRole("note")).toBeNull();
  });
});

describe("ComposeDialog", () => {
  it("shows the email as each will read it, who won't get it, and what became of each", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    vi.mocked(api.sendMessage).mockResolvedValue(
      batchOf([
        { name: "Asha Rao", status: "waiting" },
        { name: "Meera Iyer", email: null, status: "skipped", reason: "no_address" },
      ]),
    );
    vi.mocked(api.getMessage).mockResolvedValue(
      batchOf([
        { name: "Asha Rao", status: "bounced", detail: "550 5.1.1 No such user" },
        { name: "Meera Iyer", email: null, status: "skipped", reason: "no_address" },
      ]),
    );
    renderAdmin(<ComposeDialog applicationIds={["a-1", "a-2", "a-3"]} onClose={onClose} />);
    const dialog = await screen.findByRole("dialog", { name: "Email 3 candidates" });
    const preview = await within(dialog).findByRole("region", { name: "What they receive" });
    expect(await within(preview).findByText("Hello Asha, general.")).toBeVisible();
    expect(within(preview).getByText("To a-1@example.test")).toBeVisible();
    expect(within(dialog).getByRole("list", { name: "Who won't get it" })).toHaveTextContent(
      "Meera Iyer: no email address",
    );
    await user.selectOptions(within(preview).getByLabelText("What they receive"), "Ravi Kumar");
    expect(await within(preview).findByText("Hello Ravi, general.")).toBeVisible();

    // Nothing goes out before something is written.
    expect(within(dialog).getByText(/Your message is still blank/)).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Send 2 emails" })).toBeDisabled();

    // The button puts a field where the cursor is.
    const text = within(dialog).getByLabelText("Text");
    await user.clear(text);
    await user.type(text, "Dear !");
    await user.pointer({ target: text, offset: 5, keys: "[MouseLeft]" });
    await user.click(within(dialog).getByRole("button", { name: "Full name" }));
    expect(text).toHaveValue("Dear {{name}}!");
    expect(await within(preview).findByText("Dear Ravi Kumar!")).toBeVisible();

    await user.click(within(dialog).getByRole("button", { name: "Send 2 emails" }));
    expect(api.sendMessage).toHaveBeenCalledWith(
      {
        application_ids: ["a-1", "a-2", "a-3"],
        purpose: "general",
        template_id: null,
        subject: "About {{job}}: general",
        body: "Dear {{name}}!",
        send_at: null,
        again: false,
      },
      expect.any(String),
    );
    const people = await screen.findByRole("list", { name: "Who it was for" });
    expect(await within(people).findByText("Bounced", undefined, { timeout: 5000 })).toBeVisible();
    expect(people).toHaveTextContent("The mail server said: 550 5.1.1 No such user");
    expect(people).toHaveTextContent("They have no email address.");
    await user.click(screen.getAllByRole("button", { name: "Close" })[0] as HTMLElement);
    expect(onClose).toHaveBeenCalledWith(true);
  });

  it("points out a field that doesn't exist and sends nothing", async () => {
    const user = userEvent.setup();
    renderAdmin(<ComposeDialog applicationIds={["a-1"]} onClose={vi.fn()} />);
    const text = await screen.findByLabelText("Text");
    await user.click(text);
    await user.paste(" {{salary}}");
    expect(screen.getByRole("alert")).toHaveTextContent("{{salary}} isn't a detail");
    expect(screen.getByRole("button", { name: /^Send/ })).toBeDisabled();
  });

  it("sends to those who had it only when asked to", async () => {
    const user = userEvent.setup();
    vi.mocked(api.previewMessage).mockImplementation(async (body) => {
      const before = { sent_before: "2026-12-20T10:00:00Z" };
      return previewOf([
        {
          application_id: "a-1",
          name: "Asha Rao",
          ...before,
          skip: body.again ? null : "already_sent",
        },
      ])(body);
    });
    vi.mocked(api.sendMessage).mockResolvedValue(batchOf([{ status: "sent" }]));
    renderAdmin(<ComposeDialog purpose="shortlisted" applicationIds={["a-1"]} onClose={vi.fn()} />);
    expect(await screen.findByText("Asha Rao: already had it on 20 Dec 2026")).toBeVisible();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await user.click(
      screen.getByRole("checkbox", { name: "Send it again to the person who already had it" }),
    );
    await user.click(await screen.findByRole("button", { name: "Send email" }));
    expect(api.sendMessage).toHaveBeenCalledWith(
      expect.objectContaining({ again: true }),
      expect.any(String),
    );
  });

  it("sends more than one send takes in batches, and goes on past one nobody can get", async () => {
    const user = userEvent.setup();
    const ids = Array.from({ length: 450 }, (_, n) => `a-${n}`);
    const sizes: number[] = [];
    vi.mocked(api.sendMessage).mockImplementation(async (body) => {
      sizes.push(body.application_ids.length);
      if (sizes.length === 2) throw problem("nobody-to-email");
      return batchOf([{ status: "sent" }], { id: `b-${sizes.length}` });
    });
    renderAdmin(<ComposeDialog purpose="shortlisted" applicationIds={ids} onClose={vi.fn()} />);
    expect(await screen.findByText("Goes out in 3 batches of up to 200.")).toBeVisible();
    const send = await screen.findByRole("button", { name: "Send 450 emails" });
    await waitFor(() => expect(send).toBeEnabled());
    await user.click(send);
    expect(await screen.findByText("Batch 2 of 2", undefined, { timeout: 5000 })).toBeVisible();
    expect(sizes).toEqual([200, 200, 50]);
  });

  it("keeps what is left when the day's limit stops it", async () => {
    const user = userEvent.setup();
    vi.mocked(api.sendMessage).mockRejectedValue(problem("daily-limit"));
    renderAdmin(<ComposeDialog purpose="shortlisted" applicationIds={["a-1"]} onClose={vi.fn()} />);
    await user.click(await screen.findByRole("button", { name: "Send email" }));
    await waitFor(() => expect(api.sendMessage).toHaveBeenCalled());
    const again = screen.getByRole("button", { name: "Send email" });
    await waitFor(() => expect(again).toBeEnabled());
    // The same email again is the same request; a changed one is a new request.
    await user.click(again);
    await waitFor(() => expect(api.sendMessage).toHaveBeenCalledTimes(2));
    await user.type(screen.getByLabelText("Subject"), "!");
    await waitFor(() => expect(again).toBeEnabled());
    await user.click(again);
    await waitFor(() => expect(api.sendMessage).toHaveBeenCalledTimes(3));
    const keys = vi.mocked(api.sendMessage).mock.calls.map(([, key]) => key);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });
});

describe("DecisionDialog", () => {
  const PEOPLE = [
    { id: "a-1", name: "Asha Rao" },
    { id: "a-3", name: "Meera Iyer" },
  ];

  it("decides with the email shown, or without one, and only with a reason", async () => {
    const user = userEvent.setup();
    const onDecide = vi.fn();
    renderAdmin(
      <DecisionDialog
        decision="rejected"
        people={PEOPLE}
        pending={false}
        onDecide={onDecide}
        onCancel={vi.fn()}
      />,
    );
    const dialog = await screen.findByRole("dialog", { name: "Reject 2 candidates?" });
    // The organisation's own text comes first; the reason isn't part of it.
    expect(await within(dialog).findByText(/Hello Asha,\s+Not this time/)).toBeVisible();
    expect(api.previewMessage).toHaveBeenCalledWith(
      expect.objectContaining({ purpose: "rejected", template_id: "t-1", deciding: true }),
    );
    await user.click(within(dialog).getByRole("button", { name: "Reject 2 and email" }));
    expect(onDecide).not.toHaveBeenCalled();
    const reason = within(dialog).getByLabelText("Why rejected?");
    expect(reason).toHaveFocus();
    expect(reason).toBeInvalid();
    await user.type(reason, "Too little depth{Enter}");
    expect(onDecide).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Reject without email" }));
    expect(onDecide).toHaveBeenLastCalledWith({ reason: "Too little depth", email: null });
    await user.selectOptions(within(dialog).getByLabelText("When to send"), "tomorrow");
    await user.click(within(dialog).getByRole("button", { name: "Reject 2 and email" }));
    expect(onDecide).toHaveBeenLastCalledWith({
      reason: "Too little depth",
      email: {
        subject: "Your application for {{job}}",
        body: "Hello {{first_name}},\n\nNot this time.",
        template_id: "t-1",
        send_at: tomorrowMorning().toISOString(),
      },
    });
  });

  it("offers no email to someone who can't get one, and still lets them be decided about", async () => {
    renderAdmin(
      <DecisionDialog
        decision="selected"
        people={[{ id: "a-3", name: "Meera Iyer" }]}
        job="Backend Engineer"
        pending={false}
        onDecide={vi.fn()}
        onCancel={vi.fn()}
      />,
    );
    await screen.findByRole("dialog", { name: "Select Meera Iyer for Backend Engineer?" });
    expect(await screen.findByText("Meera Iyer: no email address")).toBeVisible();
    expect(screen.getByRole("button", { name: "Select and email" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Select without email" })).toBeEnabled();
  });
});

describe("JobMessages", () => {
  it("offers to tell those not told yet, and cancels what hasn't gone", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getNotTold).mockResolvedValue({
      shortlisted: NOBODY,
      selected: NOBODY,
      rejected: { count: 2, application_ids: ["a-1", "a-2"] },
    });
    const waiting = batchOf(
      [{ name: "Asha Rao", status: "scheduled", send_at: "2026-12-24T04:30:00Z" }],
      { purpose: "rejected", subject: "Your application", send_at: "2026-12-24T04:30:00Z" },
    );
    vi.mocked(api.listJobMessages).mockResolvedValue({ items: [waiting], next_cursor: null });
    vi.mocked(api.getMessage).mockResolvedValue(waiting);
    vi.mocked(api.cancelMessage).mockResolvedValue(
      batchOf([{ name: "Asha Rao", status: "cancelled", reason: "cancelled" }]),
    );
    renderAdmin(<JobMessages jobId="j-1" canManage />);
    expect(
      await screen.findByText("2 candidates who weren't selected haven't been told."),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Write to 2 people…" }));
    const compose = await screen.findByRole("dialog", { name: "Email 2 candidates" });
    await waitFor(() =>
      expect(api.previewMessage).toHaveBeenCalledWith(
        expect.objectContaining({ purpose: "rejected", deciding: false }),
      ),
    );
    await user.click(within(compose).getByRole("button", { name: "Cancel" }));

    await user.click(await screen.findByRole("button", { name: /Your application/ }));
    const batch = await screen.findByRole("dialog", { name: "Your application" });
    expect(await within(batch).findByText("Goes out 24 Dec 2026, 10:00 am")).toBeVisible();
    await user.click(
      within(batch).getByRole("button", { name: "Cancel the email that hasn't gone" }),
    );
    expect(api.cancelMessage).toHaveBeenCalledWith("b-1");
  });

  it("shows a reader what was sent, with nothing to press", async () => {
    vi.mocked(api.getNotTold).mockResolvedValue({
      shortlisted: { count: 1, application_ids: ["a-1"] },
      selected: NOBODY,
      rejected: NOBODY,
    });
    vi.mocked(api.listJobMessages).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(<JobMessages jobId="j-1" canManage={false} />);
    expect(await screen.findByText("1 shortlisted candidate hasn't been told.")).toBeVisible();
    expect(await screen.findByText("No emails yet")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Write to/ })).toBeNull();
    expect(screen.queryByRole("link", { name: "Change the standard texts" })).toBeNull();
  });
});

describe("CandidateEmails", () => {
  const FAILING: api.CandidateEmails = {
    address: "asha@old.example.test",
    blocks: [
      { reason: "bounced", detail: "550 5.1.1 No such user.", created_at: "2026-12-23T04:00:00Z" },
    ],
    items: [
      {
        id: "i-1",
        batch_id: null,
        kind: "invitation",
        purpose: null,
        subject: null,
        text: null,
        status: "bounced",
        reason: null,
        detail: "550 5.1.1 No such user.",
        created_at: "2026-12-23T04:00:00Z",
        send_at: null,
        created_by_name: "Priya",
      },
    ],
  };

  it("says that an address fails, and puts it right", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getCandidateEmails).mockResolvedValue(FAILING);
    vi.mocked(api.changeAddress)
      .mockRejectedValueOnce(problem("email-taken"))
      .mockResolvedValue({ ...FAILING, address: "asha@example.test", blocks: [] });
    renderAdmin(<CandidateEmails applicationId="a-1" canManage />);
    expect(await screen.findByText("This address doesn't take email")).toBeVisible();
    expect(screen.getByText("Interview invitation")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Change address" }));
    const field = screen.getByLabelText("Email address");
    await user.clear(field);
    await user.type(field, "asha@example.test");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Another candidate has this email address.")).toBeVisible();
    expect(field).toBeInvalid();
    vi.mocked(api.getCandidateEmails).mockResolvedValue({
      ...FAILING,
      address: "asha@example.test",
      blocks: [],
    });
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("asha@example.test")).toBeVisible();
    expect(screen.queryByText("This address doesn't take email")).toBeNull();
    expect(api.changeAddress).toHaveBeenLastCalledWith("a-1", "asha@example.test");
  });

  it("says that they asked for no more, and lets a reader only read", async () => {
    vi.mocked(api.getCandidateEmails).mockResolvedValue({
      address: "asha@example.test",
      blocks: [{ reason: "unsubscribed", detail: null, created_at: "2026-12-23T04:00:00Z" }],
      items: [],
    });
    renderAdmin(<CandidateEmails applicationId="a-1" canManage={false} />);
    expect(await screen.findByText(/They asked for no more emails/)).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("EmailTexts", () => {
  it("adds a text, shows it as a candidate would read it, and changes one", async () => {
    const user = userEvent.setup();
    vi.mocked(api.createTemplate).mockRejectedValueOnce(problem("name-taken"));
    vi.mocked(api.updateTemplate).mockResolvedValue(TEMPLATES.items[0] as api.TemplateItem);
    renderAdmin(<EmailTexts />);
    const rejected = await screen.findByRole("region", { name: "Not selected" });
    await user.click(within(rejected).getByRole("button", { name: "Add a text" }));
    const adding = await screen.findByRole("dialog", { name: "New text" });
    expect(within(adding).getByText("Hello Asha, rejected.")).toBeVisible();
    await user.type(within(adding).getByLabelText("Name"), "Kind no");
    await user.click(within(adding).getByRole("button", { name: "Save" }));
    expect(await within(adding).findByText("Another text has this name.")).toBeVisible();
    await user.click(within(adding).getAllByRole("button", { name: "Cancel" })[0] as HTMLElement);

    await user.click(within(rejected).getByRole("button", { name: "Edit Kind no" }));
    const editing = await screen.findByRole("dialog", { name: "Edit Kind no" });
    expect(within(editing).getByLabelText("For")).toBeDisabled();
    const text = within(editing).getByLabelText("Text");
    await user.clear(text);
    await user.click(text);
    await user.paste("Dear {{name}}");
    expect(within(editing).getByText("Dear Asha Rao")).toBeVisible();
    await user.click(within(editing).getByRole("button", { name: "Save" }));
    expect(api.updateTemplate).toHaveBeenCalledWith("t-1", {
      name: "Kind no",
      subject: "Your application for {{job}}",
      body: "Dear {{name}}",
    });
  });
});

describe("the texts beside the emails (ADR-0153)", () => {
  it("shows what became of each, and nothing at all where no texts are sent", async () => {
    vi.mocked(api.getCandidateEmails).mockResolvedValue({ address: null, blocks: [], items: [] });
    vi.mocked(api.getCandidateTexts).mockResolvedValue({
      agreed: ["sms"],
      items: [
        {
          id: "t-1",
          purpose: "invitation",
          channel: "sms",
          number: "+91 •••• 3210",
          text: "Acme invites you to an interview for Backend Engineer.",
          status: "failed",
          reason: "refused",
          detail: "Twilio 30003",
          created_at: "2026-12-23T06:30:00Z",
          due_at: "2026-12-23T06:30:00Z",
          sent_at: "2026-12-23T06:30:02Z",
        },
      ],
    });
    const { unmount } = renderAdmin(<CandidateEmails applicationId="a-1" canManage={false} />);
    const texts = await screen.findByRole("region", { name: "Text messages" });
    expect(texts).toHaveTextContent("The candidate agreed to SMS.");
    expect(texts).toHaveTextContent("Failed");
    expect(texts).toHaveTextContent("The provider or the phone company refused it. (Twilio 30003)");
    unmount();
    vi.mocked(api.getCandidateTexts).mockResolvedValue({ agreed: [], items: [] });
    renderAdmin(<CandidateEmails applicationId="a-2" canManage={false} />);
    expect(await screen.findByText("No emails about this job yet.")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Text messages" })).toBeNull();
  });
});
