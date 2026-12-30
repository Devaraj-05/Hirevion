import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as jobsApi from "@/jobs/api";
import { job } from "@/jobs/test-data";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as defaultsApi from "./api";
import * as api from "./assigned-api";
import * as bookingApi from "./booking-api";
import { ScheduleDialog } from "./schedule-dialog";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./assigned-api")>()),
  assignInterviews: vi.fn(),
}));
vi.mock("./booking-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./booking-api")>()),
  previewTimes: vi.fn(),
  listBookingPages: vi.fn(),
}));
vi.mock("@/jobs/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/jobs/api")>()),
  setJobStatus: vi.fn(),
}));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getInterviewDefaults: vi.fn(),
}));

function made(overrides: Partial<api.InterviewSummary> = {}): api.InterviewSummary {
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
    starts_at: "2026-12-06T04:30:00Z",
    expires_at: "2026-12-08T04:30:00Z",
    timezone: "Asia/Kolkata",
    duration_minutes: 30,
    proctoring_level: "standard",
    third_eye: "optional",
    language: "en",
    language_choice: false,
    browser: false,
    created_at: "2026-12-05T00:00:00Z",
    updated_at: "2026-12-05T00:00:00Z",
    score_hidden: false,
    questions_approval: "not_needed",
    ...overrides,
  };
}

const NAMES = { "a-1": "Asha Rao", "a-2": "Ravi Kumar", "a-3": "Meera Iyer" };

function open(ids: string[] = ["a-1"], onDone = vi.fn()) {
  renderAdmin(
    <ScheduleDialog applicationIds={ids} names={NAMES} onDone={onDone} onCancel={() => {}} />,
  );
  return onDone;
}

beforeEach(() => {
  resetNavigation("/jobs/j-1", "tab=ranking");
  vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue({
    duration_minutes: 30,
  } as defaultsApi.InterviewDefaults);
});

describe("ScheduleDialog", () => {
  it("sends the window, the length, no coding question and the invitations", async () => {
    vi.mocked(api.assignInterviews).mockResolvedValue({ created: [made()], skipped: [] });
    open(["a-1", "a-2"]);
    const dialog = await screen.findByRole("dialog", { name: "Schedule 2 interviews" });
    // The organisation's default length.
    await waitFor(() => expect(within(dialog).getByLabelText("Length")).toHaveValue("30"));
    expect(within(dialog).getByLabelText("Send the invitations now")).toBeChecked();
    await userEvent.click(within(dialog).getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() => expect(api.assignInterviews).toHaveBeenCalled());
    const sent = vi.mocked(api.assignInterviews).mock.calls[0]?.[0];
    expect(sent).toMatchObject({
      application_ids: ["a-1", "a-2"],
      duration_minutes: 30,
      invite: true,
      coding: { enabled: false, languages: ["python"], minutes: 20, difficulty: "medium" },
    });
    expect(sent).not.toHaveProperty("template_id");
    expect(Date.parse(sent?.expires_at ?? "")).toBeGreaterThan(Date.parse(sent?.starts_at ?? ""));
  });

  it("names everyone it will schedule and lets one be left out", async () => {
    vi.mocked(api.assignInterviews).mockReset().mockResolvedValue({ created: [], skipped: [] });
    open(["a-1", "a-2"]);
    const list = await screen.findByRole("list", { name: "Candidates" });
    expect(
      within(list)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Asha Rao", "Ravi Kumar"]);
    await userEvent.click(within(list).getByRole("button", { name: "Leave out Asha Rao" }));
    const dialog = screen.getByRole("dialog", { name: "Schedule an interview" });
    // The last one stays: leaving everyone out is Cancel.
    expect(within(dialog).queryByRole("button", { name: /Leave out/ })).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() =>
      expect(api.assignInterviews).toHaveBeenCalledWith(
        expect.objectContaining({ application_ids: ["a-2"] }),
      ),
    );
  });

  it("says which time zone the window is in", async () => {
    open();
    expect(await screen.findByText(/^Times are in .+\.$/)).toBeVisible();
  });

  it("starts at 45 minutes when the default isn't a length it offers", async () => {
    vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue({
      duration_minutes: 120,
    } as defaultsApi.InterviewDefaults);
    open();
    const length = await screen.findByLabelText("Length");
    await waitFor(() => expect(vi.mocked(defaultsApi.getInterviewDefaults)).toHaveBeenCalled());
    expect(length).toHaveValue("45");
    expect(
      within(length)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      "15 minutes",
      "20 minutes",
      "30 minutes",
      "45 minutes",
      "60 minutes",
      "75 minutes",
      "90 minutes",
    ]);
  });

  it("checks the window against the length before sending", async () => {
    open();
    const opens = await screen.findByLabelText("Window opens");
    const closes = screen.getByLabelText("Window closes");
    await userEvent.clear(opens);
    await userEvent.type(opens, "2027-01-10T10:00");
    await userEvent.clear(closes);
    await userEvent.type(closes, "2027-01-10T09:00");
    expect(await screen.findByText("The window must close after it opens.")).toBeInTheDocument();
    expect(closes).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("button", { name: "Schedule and invite" })).toBeDisabled();
    await userEvent.clear(closes);
    await userEvent.type(closes, "2027-01-10T10:20");
    expect(
      await screen.findByText("Leave at least 30 minutes between the times."),
    ).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Length"), "15");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Schedule and invite" })).toBeEnabled(),
    );
  });

  it("lets the coding question take at most the length less 10 minutes", async () => {
    vi.mocked(api.assignInterviews).mockResolvedValue({ created: [made()], skipped: [] });
    open();
    await userEvent.click(await screen.findByLabelText("Include a coding question"));
    await userEvent.click(screen.getByLabelText("SQL"));
    await userEvent.selectOptions(screen.getByLabelText("Length"), "20");
    // 20 minutes of coding leaves no time for the rest of a 20-minute interview.
    expect(
      await screen.findByText("Choose 5 to 10 whole minutes for a 20-minute interview."),
    ).toBeInTheDocument();
    const minutes = screen.getByLabelText("Coding minutes");
    await userEvent.clear(minutes);
    await userEvent.type(minutes, "10");
    await userEvent.selectOptions(screen.getByLabelText("Level"), "hard");
    await userEvent.click(screen.getByLabelText("Send the invitations now"));
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await waitFor(() =>
      expect(api.assignInterviews).toHaveBeenCalledWith(
        expect.objectContaining({
          duration_minutes: 20,
          invite: false,
          coding: {
            enabled: true,
            languages: ["python", "sql"],
            minutes: 10,
            difficulty: "hard",
            weight: 0,
            run_examples: true,
          },
        }),
      ),
    );
  });

  it("says what was scheduled and who was left out, in words", async () => {
    vi.mocked(api.assignInterviews).mockResolvedValue({
      created: [made(), made({ id: "iv-2", application_id: "a-2", status: "invited" })],
      skipped: [{ application_id: "a-3", code: "no-email", reason: "No email" }],
    });
    const onDone = open(["a-1", "a-2", "a-3"]);
    await userEvent.click(await screen.findByRole("button", { name: "Schedule and invite" }));
    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("2 interviews scheduled");
    expect(status).toHaveTextContent("2 invitations sent");
    expect(screen.getByText("Meera Iyer: has no email address to invite")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(onDone).toHaveBeenCalled();
  });
});

/** The organisation's defaults the dialog reads, as the API answers them. */
function defaults(overrides: Partial<defaultsApi.InterviewDefaults> = {}) {
  return {
    duration_minutes: 45,
    coding: { enabled: false, languages: ["java"], minutes: 20, weight: 20 },
    allowed_coding_languages: ["python", "java", "csharp", "cpp", "go", "sql"],
    plan_approval: false,
    ...overrides,
  } as defaultsApi.InterviewDefaults;
}

describe("The interview's language", () => {
  it("is English until somebody chooses another, and says what Hindi means", async () => {
    vi.mocked(api.assignInterviews).mockReset().mockResolvedValue({ created: [], skipped: [] });
    open();
    const language = await screen.findByLabelText("Interview language");
    expect(language).toHaveValue("en");
    await userEvent.selectOptions(language, "Hindi");
    expect(language).toHaveAccessibleDescription(/The interviewer speaks Hindi/);
    await userEvent.click(screen.getByLabelText("The candidate may change the language"));
    await userEvent.click(screen.getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() =>
      expect(api.assignInterviews).toHaveBeenCalledWith(
        expect.objectContaining({ language: "hi", language_choice: true }),
      ),
    );
  });

  it("starts from the organisation's usual language", async () => {
    vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue({
      duration_minutes: 30,
      language: "hi",
      language_choice: true,
    } as defaultsApi.InterviewDefaults);
    open();
    await waitFor(() => expect(screen.getByLabelText("Interview language")).toHaveValue("hi"));
    expect(screen.getByLabelText("The candidate may change the language")).toBeChecked();
  });
});

describe("Taking it in a browser", () => {
  it("is offered only where the organisation allows it, and is off until chosen", async () => {
    vi.mocked(api.assignInterviews).mockReset().mockResolvedValue({ created: [], skipped: [] });
    open();
    await screen.findByLabelText("Length");
    expect(screen.queryByLabelText("A browser is fine too")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() => expect(api.assignInterviews).toHaveBeenCalled());
    expect(vi.mocked(api.assignInterviews).mock.calls[0]?.[0]).not.toHaveProperty("browser");
  });

  it("says what a browser can't check, and sends the choice", async () => {
    vi.mocked(api.assignInterviews).mockReset().mockResolvedValue({ created: [], skipped: [] });
    vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue(
      defaults({ browser_interviews: true }),
    );
    open();
    const browser = await screen.findByLabelText("A browser is fine too");
    expect(browser).not.toBeChecked();
    expect(browser).toHaveAccessibleDescription(/can't check other open programs/);
    await userEvent.click(browser);
    await userEvent.click(screen.getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() =>
      expect(api.assignInterviews).toHaveBeenCalledWith(expect.objectContaining({ browser: true })),
    );
  });
});

describe("The coding question's languages and weight", () => {
  beforeEach(() => {
    vi.mocked(api.assignInterviews)
      .mockReset()
      .mockResolvedValue({ created: [made()], skipped: [] });
  });

  it("offers every language when the organisation limits none", async () => {
    open();
    await userEvent.click(await screen.findByLabelText("Include a coding question"));
    const group = screen.getByRole("group", { name: "Languages the candidate may answer in" });
    expect(
      within(group)
        .getAllByRole("checkbox")
        .map((box) => document.querySelector(`label[for="${box.id}"]`)?.textContent),
    ).toEqual(["Python", "JavaScript", "TypeScript", "Java", "C#", "C++", "Go", "SQL"]);
  });

  it("offers only the languages the organisation allows, and starts from its choice", async () => {
    vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue(defaults());
    open();
    await userEvent.click(await screen.findByLabelText("Include a coding question"));
    expect(
      await screen.findByText("Only the languages your organisation allows."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("JavaScript")).toBeNull();
    expect(screen.getByLabelText("Java")).toBeChecked();
    await userEvent.click(screen.getByLabelText("C++"));
    await userEvent.click(screen.getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() =>
      expect(api.assignInterviews).toHaveBeenCalledWith(
        expect.objectContaining({
          coding: expect.objectContaining({ languages: ["java", "cpp"], weight: 20 }),
        }),
      ),
    );
  });

  it("explains the weight in one line and keeps it from 0 to 50", async () => {
    vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue(defaults());
    open();
    await userEvent.click(await screen.findByLabelText("Include a coding question"));
    const weight = screen.getByLabelText("Coding's share of the overall score (%)");
    await waitFor(() => expect(weight).toHaveValue(20));
    expect(weight).toHaveAccessibleDescription(
      "The coding answer is 20% of the overall score and the spoken answers are 80%.",
    );
    await userEvent.clear(weight);
    await userEvent.type(weight, "0");
    expect(weight).toHaveAccessibleDescription(/doesn't change the overall score/);
    await userEvent.clear(weight);
    await userEvent.type(weight, "60");
    expect(weight).toBeInvalid();
    expect(weight).toHaveAccessibleDescription("Choose a whole number from 0 to 50.");
    expect(screen.getByRole("button", { name: "Schedule and invite" })).toBeDisabled();
  });

  it("asks for a language when the last one is taken away", async () => {
    open();
    await userEvent.click(await screen.findByLabelText("Include a coding question"));
    await userEvent.click(screen.getByLabelText("Python"));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose at least one language.");
    expect(screen.getByRole("button", { name: "Schedule and invite" })).toBeDisabled();
  });

  it("says the invitation waits for the questions to be approved, and leads to them", async () => {
    vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue(
      defaults({ plan_approval: true }),
    );
    vi.mocked(api.assignInterviews).mockResolvedValue({
      created: [made({ status: "scheduled", questions_approval: "waiting" })],
      skipped: [],
    });
    open();
    expect(
      await screen.findByText(
        "Each invitation goes out once you've approved that interview's questions.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Schedule and invite" }));
    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("The invitation waits until the questions are approved.");
    expect(within(status).getByRole("link", { name: "Look at the questions" })).toHaveAttribute(
      "href",
      "/interviews/iv-1/questions",
    );
  });
});

describe("Scheduling for a job that isn't open", () => {
  beforeEach(() => {
    vi.mocked(api.assignInterviews).mockReset();
    vi.mocked(jobsApi.setJobStatus).mockReset();
  });

  function openFor(status: jobsApi.JobStatus, canOpen = true) {
    renderAdmin(
      <ScheduleDialog
        applicationIds={["a-1"]}
        names={NAMES}
        job={{ id: "j-1", status, canOpen }}
        onDone={vi.fn()}
        onCancel={() => {}}
      />,
    );
  }

  it("opens a draft job first, then schedules", async () => {
    const order: string[] = [];
    vi.mocked(jobsApi.setJobStatus).mockImplementation(async () => {
      order.push("open");
      return job({ id: "j-1", status: "open" });
    });
    vi.mocked(api.assignInterviews).mockImplementation(async () => {
      order.push("schedule");
      return { created: [made()], skipped: [] };
    });
    openFor("draft");
    const dialog = await screen.findByRole("dialog", { name: "Schedule an interview" });
    expect(
      within(dialog).getByText(
        "This job is a draft. Interviews are only for open jobs, so it will be opened first.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Open job, schedule and invite" }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("1 interview scheduled");
    expect(jobsApi.setJobStatus).toHaveBeenCalledWith("j-1", "open");
    expect(order).toEqual(["open", "schedule"]);
  });

  it("resumes a paused job first", async () => {
    vi.mocked(jobsApi.setJobStatus).mockResolvedValue(job({ id: "j-1", status: "open" }));
    vi.mocked(api.assignInterviews).mockResolvedValue({ created: [made()], skipped: [] });
    openFor("paused");
    const dialog = await screen.findByRole("dialog", { name: "Schedule an interview" });
    await userEvent.click(within(dialog).getByLabelText("Send the invitations now"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Resume job and schedule" }));
    await waitFor(() => expect(api.assignInterviews).toHaveBeenCalled());
    expect(jobsApi.setJobStatus).toHaveBeenCalledWith("j-1", "open");
  });

  it("schedules nothing when the job can't be opened yet", async () => {
    vi.mocked(jobsApi.setJobStatus).mockRejectedValue(
      new ApiProblem({
        type: "about:blank",
        title: "Add what an open job needs first",
        status: 422,
        code: "job-incomplete",
        detail: "required skills",
      }),
    );
    openFor("draft");
    await userEvent.click(
      await screen.findByRole("button", { name: "Open job, schedule and invite" }),
    );
    await waitFor(() => expect(jobsApi.setJobStatus).toHaveBeenCalled());
    expect(api.assignInterviews).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "Schedule an interview" })).toBeInTheDocument();
  });

  it("can't schedule for a closed job, or one the reader can't open", async () => {
    openFor("closed");
    const dialog = await screen.findByRole("dialog", { name: "Schedule an interview" });
    expect(
      within(dialog).getByText("This job is closed, so no interviews can be scheduled for it."),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Schedule and invite" })).toBeDisabled();
  });

  it("asks for the job to be opened when the reader can't open it", async () => {
    openFor("draft", false);
    const dialog = await screen.findByRole("dialog", { name: "Schedule an interview" });
    expect(
      within(dialog).getByText(
        "This job is a draft. Interviews are only for open jobs; ask the job's recruiter to open it.",
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Schedule and invite" })).toBeDisabled();
  });
});

describe("when candidates choose the time", () => {
  const TIMES = ["2026-12-24T04:30:00Z", "2026-12-24T05:15:00Z", "2026-12-28T04:30:00Z"];

  async function choosing(ids: string[] = ["a-1", "a-2"]) {
    const onDone = open(ids);
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByLabelText("Length")).toHaveValue("30"));
    await userEvent.click(within(dialog).getByRole("radio", { name: "Candidates choose a time" }));
    return { dialog, onDone };
  }

  beforeEach(() => {
    vi.mocked(api.assignInterviews).mockReset();
    vi.mocked(api.assignInterviews).mockResolvedValue({ created: [made()], skipped: [] });
    vi.mocked(bookingApi.previewTimes).mockReset();
    vi.mocked(bookingApi.previewTimes).mockResolvedValue(TIMES);
    vi.mocked(bookingApi.listBookingPages).mockReset();
    vi.mocked(bookingApi.listBookingPages).mockResolvedValue([]);
  });

  it("offers the days and hours, without the times taken out", async () => {
    const { dialog } = await choosing();
    expect(within(dialog).queryByLabelText("Window opens")).toBeNull();
    expect(await within(dialog).findByText(/3 times, 15 places/)).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Saturday" }));
    const chips = within(dialog).getAllByRole("button", { name: /Dec, / });
    expect(chips).toHaveLength(3);
    await userEvent.click(chips[1] as HTMLElement);
    expect(chips[1]).toHaveAttribute("aria-pressed", "false");
    expect(await within(dialog).findByText(/2 times, 10 places/)).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() => expect(api.assignInterviews).toHaveBeenCalled());
    const sent = vi.mocked(api.assignInterviews).mock.calls[0]?.[0];
    expect(sent).not.toHaveProperty("starts_at");
    expect(sent).not.toHaveProperty("booking_page_id");
    expect(sent?.booking).toMatchObject({
      slot_minutes: 30,
      per_time: 5,
      notice_minutes: 120,
      book_by: null,
      pattern: { weekdays: [0, 1, 2, 3, 4, 5], opens: "10:00", closes: "17:00" },
      leave_out: [TIMES[1]],
    });
  });

  it("takes an added time in the zone of the other times, not where the recruiter sits", async () => {
    const { dialog } = await choosing();
    await userEvent.click(within(dialog).getByRole("button", { name: "More rules" }));
    await userEvent.selectOptions(
      within(dialog).getByLabelText("Time zone of these hours"),
      "America/New_York",
    );
    await userEvent.type(within(dialog).getByLabelText("Add a time"), "2026-12-28T18:00");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    await waitFor(() =>
      expect(vi.mocked(bookingApi.previewTimes).mock.lastCall?.[0]).toMatchObject({
        timezone: "America/New_York",
        times: ["2026-12-28T23:00:00.000Z"],
      }),
    );
  });

  it("warns when there are fewer places than candidates, and stops an offer of none", async () => {
    const { dialog } = await choosing(["a-1", "a-2", "a-3"]);
    vi.mocked(bookingApi.previewTimes).mockResolvedValue([TIMES[0] as string]);
    const each = within(dialog).getByLabelText("People per time");
    await userEvent.clear(each);
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Choose 1 to 200 people.");
    expect(within(dialog).getByRole("button", { name: "Schedule and invite" })).toBeDisabled();
    await userEvent.type(each, "2");
    expect(await within(dialog).findByText(/1 time, 2 places/)).toBeVisible();
    expect(within(dialog).getByText(/some will find no time/)).toBeVisible();
    vi.mocked(bookingApi.previewTimes).mockResolvedValue([]);
    await userEvent.selectOptions(within(dialog).getByLabelText("Length"), "60");
    expect(await within(dialog).findByText(/no room for a 60-minute interview/)).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Schedule and invite" })).toBeDisabled();
  });

  it("can use times that are offered already", async () => {
    vi.mocked(bookingApi.listBookingPages).mockResolvedValue([
      {
        id: "p-1",
        job_id: "j-1",
        timezone: "Asia/Kolkata",
        slot_minutes: 45,
        per_time: 2,
        notice_minutes: 120,
        change_minutes: 120,
        book_by: null,
        is_open: true,
        created_at: "2026-12-23T04:30:00Z",
        times: [],
        free: 7,
        choosing: 1,
        no_time: 0,
      },
    ]);
    renderAdmin(
      <ScheduleDialog
        applicationIds={["a-1"]}
        names={NAMES}
        job={{ id: "j-1", status: "open", canOpen: true }}
        onDone={vi.fn()}
        onCancel={() => {}}
      />,
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: "Candidates choose a time" }));
    await userEvent.selectOptions(await within(dialog).findByLabelText("Times"), "p-1");
    expect(within(dialog).queryByLabelText("First day")).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() => expect(api.assignInterviews).toHaveBeenCalled());
    const sent = vi.mocked(api.assignInterviews).mock.calls[0]?.[0];
    expect(sent?.booking_page_id).toBe("p-1");
    expect(sent).not.toHaveProperty("booking");
  });
});
