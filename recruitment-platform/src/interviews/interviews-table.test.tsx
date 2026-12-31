import { toast } from "@hirevion/ui";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { answerMessages } from "@/messages/test-data";
import * as review from "@/review/api";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as defaultsApi from "./api";
import * as api from "./assigned-api";
import { InterviewsTable } from "./interviews-table";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/messages/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/messages/api")>()),
  listTemplates: vi.fn(),
  previewMessage: vi.fn(),
  getCandidateEmails: vi.fn(),
}));
vi.mock("@hirevion/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@hirevion/ui")>()),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("./assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./assigned-api")>()),
  listInterviews: vi.fn(),
  sendInvitation: vi.fn(),
  rescheduleInterview: vi.fn(),
  cancelInterview: vi.fn(),
  setInterviewBrowser: vi.fn(),
}));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getInterviewDefaults: vi.fn(),
}));
vi.mock("@/review/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/review/api")>()),
  changeHiringStatus: vi.fn(),
}));

function row(overrides: Partial<api.InterviewSummary> = {}): api.InterviewSummary {
  return {
    id: "iv-1",
    reference: "IV-0001",
    status: "invited",
    candidate: { id: "c-1", name: "Asha Rao" },
    candidate_email: "asha@example.test",
    job_id: "j-1",
    job_title: "Backend Engineer",
    application_id: "a-1",
    template_id: "t-1",
    template_version: 1,
    starts_at: "2026-12-08T04:30:00Z",
    expires_at: "2026-12-09T04:30:00Z",
    timezone: "Asia/Kolkata",
    duration_minutes: 30,
    proctoring_level: "standard",
    third_eye: "optional",
    language: "en",
    language_choice: false,
    browser: false,
    created_at: "2026-12-06T00:00:00Z",
    updated_at: "2026-12-06T00:00:00Z",
    hiring_status: "interview_invited",
    // The result waits for the interview: nothing to give while it's still to come.
    result_choices: [],
    overall_score: null,
    score_hidden: false,
    questions_approval: "not_needed",
    ...overrides,
  };
}

const ASHA = row();
const RAVI = row({
  id: "iv-2",
  reference: "IV-0002",
  status: "evaluated",
  candidate: { id: "c-2", name: "Ravi Kumar" },
  candidate_email: "ravi@example.test",
  application_id: "a-2",
  hiring_status: "interview_completed",
  result_choices: ["selected", "rejected", "on_hold", "additional_review"],
  overall_score: 7.4,
});

function listed(items: api.InterviewSummary[], next: string | null = null) {
  vi.mocked(api.listInterviews).mockResolvedValue({ items, next_cursor: next });
}

function show(props: Partial<Parameters<typeof InterviewsTable>[0]> = {}) {
  renderAdmin(<InterviewsTable jobId="j-1" canManage canReview {...props} />);
}

async function rowOf(name: string) {
  const cell = await screen.findByText(name);
  const found = cell.closest("tr");
  if (!found) throw new Error(`no row for ${name}`);
  return found;
}

beforeEach(() => {
  resetNavigation("/jobs/j-1", "tab=interviews");
  answerMessages();
  vi.mocked(api.listInterviews).mockReset();
  vi.mocked(review.changeHiringStatus).mockReset();
  vi.mocked(toast.success).mockReset();
});

describe("InterviewsTable", () => {
  it("lists the job's interviews with the email, the status and the score in words", async () => {
    listed([ASHA, RAVI]);
    show();
    const asha = await rowOf("Asha Rao");
    expect(asha).toHaveTextContent("asha@example.test");
    expect(asha).toHaveTextContent("Invited");
    expect(within(asha).queryByRole("button", { name: /Result for/ })).toBeNull();
    expect(asha).toHaveTextContent("Pending");
    const ravi = await rowOf("Ravi Kumar");
    expect(ravi).toHaveTextContent("Evaluated");
    expect(ravi).toHaveTextContent("7.4");
    expect(ravi).toHaveTextContent("Good");
    expect(api.listInterviews).toHaveBeenCalledWith({ job_id: "j-1", cursor: null, limit: 25 });
  });

  it("says who still has to choose a time, and what they answered", async () => {
    listed([
      row({
        booking: {
          page_id: "p-1",
          booked: false,
          no_time_at: "2026-12-07T04:30:00Z",
          no_time_note: "Only after 6 pm",
        },
      }),
      row({
        id: "iv-3",
        candidate: { id: "c-3", name: "Meera Iyer" },
        booking: { page_id: "p-1", booked: true, no_time_at: null, no_time_note: null },
        calendar: { google: "https://calendar.google.test/x", outlook: "https://outlook.test/x" },
      }),
    ]);
    show();
    const asha = await rowOf("Asha Rao");
    expect(asha).toHaveTextContent(/Choosing a time, until 9 Dec 2026/);
    expect(asha).toHaveTextContent("No time suits");
    expect(asha).toHaveTextContent("“Only after 6 pm”");
    const meera = await rowOf("Meera Iyer");
    expect(meera).not.toHaveTextContent("Choosing");
    await userEvent.click(within(meera).getByRole("button", { name: /Actions/ }));
    expect(await screen.findByRole("menuitem", { name: "Google Calendar" })).toHaveAttribute(
      "href",
      "https://calendar.google.test/x",
    );
    expect(screen.getByRole("menuitem", { name: "Calendar file" })).toHaveAttribute(
      "href",
      "/api/v1/interviews/iv-3/calendar.ics",
    );
  });

  it("opens a finished interview's evaluation from the candidate's name", async () => {
    listed([ASHA, RAVI]);
    show();
    expect(await screen.findByRole("link", { name: "Ravi Kumar" })).toHaveAttribute(
      "href",
      "/evaluation?job=j-1&interview=iv-2",
    );
    // Nothing to open yet: this one is still to come.
    expect(screen.queryByRole("link", { name: "Asha Rao" })).toBeNull();
  });

  it("says what a result does and asks why before giving it", async () => {
    listed([ASHA, RAVI]);
    vi.mocked(review.changeHiringStatus).mockResolvedValue({} as review.HiringState);
    show();
    await userEvent.click(
      within(await rowOf("Ravi Kumar")).getByRole("button", { name: /Result for Ravi Kumar/ }),
    );
    const choices = await screen.findByRole("group", { name: "Result for Ravi Kumar" });
    expect(
      within(choices)
        .getAllByRole("button")
        .map((choice) => choice.textContent),
    ).toEqual(["Selected", "Rejected", "On hold", "Additional review"]);
    await userEvent.click(within(choices).getByRole("button", { name: "Rejected" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Reject Ravi Kumar for Backend Engineer?",
    });
    const reason = within(dialog).getByLabelText("Why rejected?");
    const confirm = within(dialog).getByRole("button", { name: "Reject without email" });
    await userEvent.click(confirm);
    expect(await within(dialog).findByText("Write the reason first.")).toBeVisible();
    expect(review.changeHiringStatus).not.toHaveBeenCalled();
    await userEvent.type(reason, "Too little PostgreSQL depth");
    await userEvent.click(confirm);
    await waitFor(() =>
      expect(review.changeHiringStatus).toHaveBeenCalledWith("a-2", {
        status: "rejected",
        reason: "Too little PostgreSQL depth",
      }),
    );
    expect(toast.success).toHaveBeenCalledWith("Ravi Kumar: rejected", {});
    await waitFor(() => expect(api.listInterviews).toHaveBeenCalledTimes(2));
  });

  it("offers only what the API allows, and shows a result nobody may change as text", async () => {
    listed([
      row({
        id: "iv-4",
        application_id: "a-4",
        candidate: { id: "c-4", name: "Kiran Das" },
        status: "cancelled",
        hiring_status: "shortlisted",
        result_choices: ["rejected", "on_hold", "additional_review"],
      }),
      row({
        id: "iv-3",
        application_id: "a-3",
        candidate: { id: "c-3", name: "Meera Iyer" },
        status: "evaluated",
        hiring_status: "selected",
        result_choices: [],
      }),
    ]);
    show();
    await userEvent.click(
      within(await rowOf("Kiran Das")).getByRole("button", {
        name: "Result for Kiran Das: Pending",
      }),
    );
    const choices = await screen.findByRole("group", { name: "Result for Kiran Das" });
    expect(
      within(choices)
        .getAllByRole("button")
        .map((choice) => choice.textContent),
    ).toEqual(["Rejected", "On hold", "Additional review"]);
    const meera = await rowOf("Meera Iyer");
    expect(within(meera).queryByRole("button", { name: /Result for/ })).toBeNull();
    expect(meera).toHaveTextContent("Selected");
  });

  it("offers in the row menu what the interview's status allows", async () => {
    listed([ASHA, RAVI]);
    show();
    await userEvent.click(
      within(await rowOf("Asha Rao")).getByRole("button", { name: "Actions for Asha Rao" }),
    );
    let menu = await screen.findByRole("menu");
    expect(
      within(menu)
        .getAllByRole("menuitem")
        .map((item) => item.textContent),
    ).toEqual([
      "See the questions",
      "Resend invitation",
      "Reschedule",
      "Change the language",
      "Allow a browser",
      "Technical details",
      "Cancel interview",
    ]);
    expect(within(menu).getByRole("menuitem", { name: "See the questions" })).toHaveAttribute(
      "href",
      "/interviews/iv-1/questions",
    );
    await userEvent.keyboard("{Escape}");
    await userEvent.click(
      within(await rowOf("Ravi Kumar")).getByRole("button", { name: "Actions for Ravi Kumar" }),
    );
    menu = await screen.findByRole("menu");
    const open = within(menu).getByRole("menuitem", { name: "Open evaluation" });
    expect(open).toHaveAttribute("href", "/evaluation?job=j-1&interview=iv-2");
    expect(
      within(menu)
        .getAllByRole("menuitem")
        .map((item) => item.textContent),
    ).toEqual(["Open evaluation", "Technical details"]);
  });

  it("offers a reader who can only look the questions of an interview to come, nothing else", async () => {
    listed([ASHA, RAVI]);
    show({ canManage: false, canReview: false });
    await rowOf("Ravi Kumar");
    expect(screen.queryByRole("button", { name: "Actions for Ravi Kumar" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Actions for Asha Rao" }));
    expect(within(await screen.findByRole("menu")).getAllByRole("menuitem")).toHaveLength(1);
  });

  it("shows whose questions wait for approval, and holds their invitation back", async () => {
    listed([row({ status: "scheduled", questions_approval: "waiting" })]);
    show();
    const asha = await rowOf("Asha Rao");
    expect(within(asha).getByRole("link", { name: "Questions to approve" })).toHaveAttribute(
      "href",
      "/interviews/iv-1/questions",
    );
    await userEvent.click(within(asha).getByRole("button", { name: "Actions for Asha Rao" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).queryByRole("menuitem", { name: /invitation/ })).toBeNull();
  });

  it("says there isn't enough to score, and why, instead of a number", async () => {
    listed([
      { ...RAVI, overall_score: null, withheld_reason: "too_few_answers" },
      row({
        id: "iv-3",
        candidate: { id: "c-3", name: "Meera Iyer" },
        status: "evaluated",
        score_hidden: true,
      }),
    ]);
    show();
    const ravi = await rowOf("Ravi Kumar");
    expect(ravi).toHaveTextContent("Not enough to score");
    expect(ravi).toHaveTextContent("Too few questions were answered");
    expect(await rowOf("Meera Iyer")).toHaveTextContent("Hidden until you've scored it");
  });

  it("resends the invitation", async () => {
    listed([ASHA]);
    vi.mocked(api.sendInvitation).mockResolvedValue({} as api.Interview);
    show();
    await userEvent.click(
      within(await rowOf("Asha Rao")).getByRole("button", { name: "Actions for Asha Rao" }),
    );
    await userEvent.click(await screen.findByRole("menuitem", { name: "Resend invitation" }));
    await waitFor(() => expect(api.sendInvitation).toHaveBeenCalledWith("iv-1"));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Invitation sent", {}));
  });

  it("reschedules with the new window and cancels only with a reason", async () => {
    listed([ASHA]);
    vi.mocked(api.rescheduleInterview).mockResolvedValue({} as api.Interview);
    vi.mocked(api.cancelInterview).mockResolvedValue({} as api.Interview);
    show();
    await userEvent.click(
      within(await rowOf("Asha Rao")).getByRole("button", { name: "Actions for Asha Rao" }),
    );
    await userEvent.click(await screen.findByRole("menuitem", { name: "Reschedule" }));
    const dialog = await screen.findByRole("dialog", { name: "Reschedule the interview" });
    const closes = within(dialog).getByLabelText("Window closes");
    await userEvent.clear(closes);
    await userEvent.type(closes, "2026-12-10T18:00");
    await userEvent.type(within(dialog).getByLabelText(/Reason/), "Asked for more time");
    await userEvent.click(within(dialog).getByRole("button", { name: "Reschedule" }));
    await waitFor(() =>
      expect(api.rescheduleInterview).toHaveBeenCalledWith("iv-1", {
        starts_at: new Date(ASHA.starts_at).toISOString(),
        expires_at: new Date("2026-12-10T18:00").toISOString(),
        reason: "Asked for more time",
      }),
    );

    await userEvent.click(
      within(await rowOf("Asha Rao")).getByRole("button", { name: "Actions for Asha Rao" }),
    );
    await userEvent.click(await screen.findByRole("menuitem", { name: "Cancel interview" }));
    const cancel = await screen.findByRole("dialog", { name: "Cancel the interview" });
    const confirm = within(cancel).getByRole("button", { name: "Cancel interview" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(cancel).getByLabelText(/Reason/), "Role filled");
    await userEvent.click(confirm);
    await waitFor(() => expect(api.cancelInterview).toHaveBeenCalledWith("iv-1", "Role filled"));
  });

  /** Opens the question about a browser, in an organisation that offers it or not (ADR-0164). */
  async function askForBrowser(offered: boolean) {
    vi.mocked(api.setInterviewBrowser)
      .mockReset()
      .mockResolvedValue({} as api.Interview);
    vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue({
      browser_interviews: offered,
    } as defaultsApi.InterviewDefaults);
    listed([ASHA]);
    show();
    await userEvent.click(
      within(await rowOf("Asha Rao")).getByRole("button", { name: "Actions for Asha Rao" }),
    );
    await userEvent.click(await screen.findByRole("menuitem", { name: "Allow a browser" }));
    return screen.findByRole("dialog", { name: "Let this candidate use a browser?" });
  }

  it("lets one candidate use a browser, where the organisation offers it", async () => {
    const dialog = await askForBrowser(true);
    const allow = within(dialog).getByRole("button", { name: "Allow a browser" });
    await waitFor(() => expect(allow).toBeEnabled());
    expect(within(dialog).queryByRole("note")).toBeNull();
    await userEvent.click(allow);
    await waitFor(() => expect(api.setInterviewBrowser).toHaveBeenCalledWith("iv-1", true));
  });

  it("says that the organisation doesn't offer a browser", async () => {
    const dialog = await askForBrowser(false);
    expect(await within(dialog).findByRole("note")).toHaveTextContent("Windows app only");
    expect(within(dialog).getByRole("button", { name: "Allow a browser" })).toBeDisabled();
    expect(api.setInterviewBrowser).not.toHaveBeenCalled();
  });

  it("asks for the Windows app again", async () => {
    vi.mocked(api.setInterviewBrowser).mockResolvedValue({} as api.Interview);
    listed([row({ browser: true })]);
    show();
    await userEvent.click(
      within(await rowOf("Asha Rao")).getByRole("button", { name: "Actions for Asha Rao" }),
    );
    await userEvent.click(await screen.findByRole("menuitem", { name: "Windows app only" }));
    const dialog = await screen.findByRole("dialog", { name: "Ask for the Windows app again?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Windows app only" }));
    await waitFor(() => expect(api.setInterviewBrowser).toHaveBeenCalledWith("iv-1", false));
  });

  it("says when the job has no interviews yet", async () => {
    listed([]);
    show();
    expect(await screen.findByText("No interviews for this job yet")).toBeVisible();
  });

  it("pages through the interviews", async () => {
    listed([ASHA], "next-1");
    show();
    await rowOf("Asha Rao");
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(api.listInterviews).toHaveBeenLastCalledWith({
        job_id: "j-1",
        cursor: "next-1",
        limit: 25,
      }),
    );
  });
});
