import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { ApplicationForm } from "./application-form";
import { type ApplyForm, renewForm, sendApplication } from "./apply";
import { solve } from "./work";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
// The wait for the API's three seconds is nothing here.
vi.mock("./work", () => ({ solve: vi.fn(), pause: async () => undefined }));
vi.mock("./apply", async (original) => ({
  ...(await original<typeof import("./apply")>()),
  sendApplication: vi.fn(),
  renewForm: vi.fn(),
}));

const FORM: ApplyForm = {
  ticket: "ticket-1",
  work_bits: 16,
  questions: [
    {
      id: "start",
      kind: "yes_no",
      label: "Can you start in January?",
      required: true,
      options: [],
    },
    {
      id: "shift",
      kind: "choice",
      label: "Which shift?",
      required: false,
      options: ["Day", "Night"],
    },
  ],
  consents: [
    {
      purpose: "application",
      required: true,
      text: "Acme may keep what I send.",
      policies: ["privacy"],
    },
    {
      purpose: "future_jobs",
      required: false,
      text: "Keep me for later jobs.",
      policies: ["deletion"],
    },
  ],
};

beforeEach(() => {
  push.mockReset();
  vi.mocked(solve).mockReset().mockResolvedValue("42");
  vi.mocked(sendApplication).mockReset().mockResolvedValue(null);
  vi.mocked(renewForm).mockReset();
});

function fill() {
  const type = (label: RegExp, value: string) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  type(/^Your name/, "Asha R");
  type(/^Email/, "asha@example.test");
  type(/^Can you start/, "yes");
  fireEvent.click(screen.getByLabelText(/^Acme may keep/));
}

describe("the application form", () => {
  it("can be posted by the browser itself", () => {
    const { container } = renderWithIntl(
      <ApplicationForm slug="acme" jobId="job-1" company="Acme" form={FORM} />,
    );
    const form = container.querySelector("form");
    expect(form).toHaveAttribute("action", "/api/v1/careers/acme/jobs/job-1/applications");
    expect(form).toHaveAttribute("method", "post");
    expect(form).toHaveAttribute("enctype", "multipart/form-data");
    expect(container.querySelector("[name=ticket]")).toHaveValue("ticket-1");
    expect(
      [...container.querySelectorAll("[name]")].map((field) => field.getAttribute("name")),
    ).toEqual([
      "ticket",
      "locale",
      "home_page",
      "name",
      "email",
      "phone",
      "resume",
      "answer_start",
      "answer_shift",
      "agree",
      "agree",
    ]);
    for (const name of ["name", "email", "resume", "answer_start"]) {
      expect(container.querySelector(`[name=${name}]`)).toBeRequired();
    }
    expect(screen.getByLabelText(/^Acme may keep/)).toBeRequired();
    // Agreeing to be kept for later is a choice, and nothing is ticked for anyone.
    expect(screen.getByLabelText(/^Keep me for later/)).not.toBeRequired();
    expect(container.querySelectorAll("input:checked")).toHaveLength(0);
    expect(screen.getByRole("link", { name: "Privacy policy" })).toHaveAttribute(
      "href",
      "/notices/privacy",
    );
  });

  it("hides the field for programs from people and screen readers", () => {
    const { container } = renderWithIntl(
      <ApplicationForm slug="acme" jobId="job-1" company="Acme" form={FORM} />,
    );
    const trap = container.querySelector("[name=home_page]");
    expect(trap).toHaveAttribute("tabindex", "-1");
    expect(trap?.closest("[aria-hidden=true]")).not.toBeNull();
  });

  it("sends the answers with the sum's result and goes to the next page", async () => {
    const { container } = renderWithIntl(
      <ApplicationForm slug="acme" jobId="job-1" company="Acme" form={FORM} />,
    );
    fill();
    fireEvent.submit(container.querySelector("form") as HTMLFormElement);
    await waitFor(() => expect(push).toHaveBeenCalledWith("/careers/acme/jobs/job-1/sent"));
    const body = vi.mocked(sendApplication).mock.calls[0]?.[2] as FormData;
    expect(Object.fromEntries(body)).toMatchObject({
      name: "Asha R",
      email: "asha@example.test",
      answer_start: "yes",
      agree: "application",
      ticket: "ticket-1",
      solution: "42",
      home_page: "",
    });
  });

  it("puts a refusal beside its field and keeps what was written", async () => {
    vi.mocked(sendApplication).mockResolvedValue({ code: "email-invalid", field: "email" });
    const { container } = renderWithIntl(
      <ApplicationForm slug="acme" jobId="job-1" company="Acme" form={FORM} />,
    );
    fill();
    fireEvent.submit(container.querySelector("form") as HTMLFormElement);
    const email = await screen.findByLabelText(/^Email/);
    await waitFor(() => expect(email).toBeInvalid());
    expect(email).toHaveAccessibleDescription("Give an email address like name@example.com.");
    expect(email).toHaveFocus();
    expect(email).toHaveValue("asha@example.test");
    expect(push).not.toHaveBeenCalled();
  });

  it("asks for a new ticket when the page was open too long, and sends once more", async () => {
    vi.mocked(sendApplication).mockResolvedValueOnce({ code: "form-stale", field: "ticket" });
    vi.mocked(renewForm).mockResolvedValue({ ...FORM, ticket: "ticket-2" });
    const { container } = renderWithIntl(
      <ApplicationForm slug="acme" jobId="job-1" company="Acme" form={FORM} />,
    );
    fill();
    fireEvent.submit(container.querySelector("form") as HTMLFormElement);
    await waitFor(() => expect(push).toHaveBeenCalled());
    const last = vi.mocked(sendApplication).mock.calls.at(-1)?.[2] as FormData;
    expect(last.get("ticket")).toBe("ticket-2");
    expect(sendApplication).toHaveBeenCalledTimes(2);
  });

  it("says what was wrong with a form the browser posted, and how to get it back", () => {
    renderWithIntl(
      <ApplicationForm
        slug="acme"
        jobId="job-1"
        company="Acme"
        form={FORM}
        problem={{ code: "rate-limited", field: null }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Too many applications");
    expect(screen.getByText(/Back button/)).toBeVisible();
  });
});
