import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { JobsTable } from "./jobs-table";
import { job } from "./test-data";
import { PasteJobButton, UploadJobsButton, UploadJobsSheet } from "./upload-jobs";

vi.setConfig({ testTimeout: 15_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  listJobs: vi.fn(),
  getJobChoices: vi.fn(),
  importJob: vi.fn(),
  importJobText: vi.fn(),
  getJob: vi.fn(),
}));

function summary(overrides: Partial<api.JobSummary>): api.JobSummary {
  return {
    id: "j-1",
    number: 42,
    reference: "JOB-0042",
    title: "Backend Engineer",
    status: "open",
    department_id: null,
    department_name: null,
    location: "Pune",
    work_model: "hybrid",
    employment_type: "full_time",
    recruiter_id: "u-asha",
    recruiter_name: "Asha Rao",
    resumes: 312,
    ranked: 180,
    interviews: 24,
    completed: 0,
    selected: 0,
    description_status: "parsed",
    created_at: "2026-10-01T00:00:00Z",
    updated_at: "2026-10-02T00:00:00Z",
    ...overrides,
  };
}

beforeEach(() => {
  resetNavigation("/jobs");
  vi.mocked(api.getJobChoices).mockResolvedValue({
    departments: [],
    interview_templates: [],
    teams: [],
    people: [
      { id: "u-asha", name: "Asha Rao" },
      { id: "u-ravi", name: "Ravi Kumar" },
    ],
  });
  vi.mocked(api.listJobs).mockReset();
  vi.mocked(api.listJobs).mockResolvedValue({
    items: [
      summary({}),
      summary({
        id: "j-2",
        number: 7,
        reference: "JOB-0007",
        title: "Analyst",
        status: "draft",
        resumes: 0,
        ranked: 0,
        interviews: 0,
        description_status: "parsing",
      }),
    ],
    next_cursor: null,
  });
});

describe("JobsTable", () => {
  it("lists each job with its status and where it stands", async () => {
    renderAdmin(<JobsTable canCreate />);
    const link = await screen.findByRole("link", { name: "Backend Engineer" });
    expect(link).toHaveAttribute("href", "/jobs/j-1");
    const row = within(link.closest("tr") as HTMLElement);
    expect(row.getByText("JOB-0042")).toBeInTheDocument();
    expect(row.getByText("Open")).toBeInTheDocument();
    const strip = row.getByRole("group", { name: "Where this job stands" });
    expect(
      within(strip)
        .getAllByRole("definition")
        .map((value) => value.textContent),
    ).toEqual(["312", "180", "24", "0", "0"]);
    // A recruiter sees only their own jobs, so whose each one is goes unsaid.
    expect(row.queryByText(/Asha Rao/)).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Recruiter" })).not.toBeInTheDocument();
  });

  it("says when a job's description is still being read, and looks again", async () => {
    renderAdmin(<JobsTable canCreate />);
    const link = await screen.findByRole("link", { name: "Analyst" });
    expect(
      within(link.closest("tr") as HTMLElement).getByText("Reading the description…"),
    ).toBeInTheDocument();
    await waitFor(() => expect(api.listJobs).toHaveBeenCalledTimes(2), { timeout: 5_000 });
  });

  it("shows the admin whose each job is, and filters by recruiter", async () => {
    const user = userEvent.setup();
    renderAdmin(<JobsTable canCreate canSeeRecruiters />);
    const link = await screen.findByRole("link", { name: "Backend Engineer" });
    expect(
      within(link.closest("tr") as HTMLElement).getByText("JOB-0042 · Asha Rao"),
    ).toBeInTheDocument();
    const filter = screen.getByRole("combobox", { name: "Recruiter" });
    await screen.findByRole("option", { name: "Ravi Kumar" });
    await user.selectOptions(filter, "u-ravi");
    expect(router.replace).toHaveBeenCalledWith(expect.stringContaining("recruiter=u-ravi"), {
      scroll: false,
    });
  });

  it("filters by the status tab and recruiter, and searches", async () => {
    resetNavigation("/jobs", "status=draft&recruiter=u-ravi");
    const user = userEvent.setup();
    renderAdmin(<JobsTable canCreate={false} canSeeRecruiters />);
    await waitFor(() =>
      expect(api.listJobs).toHaveBeenCalledWith(
        expect.objectContaining({ status: "draft", recruiter_id: "u-ravi", limit: 25 }),
      ),
    );
    await user.type(screen.getByRole("searchbox"), "JOB-0007{Enter}");
    expect(router.replace).toHaveBeenCalledWith(expect.stringContaining("q=JOB-0007"), {
      scroll: false,
    });
  });

  it("invites the first upload when there are no jobs", async () => {
    const user = userEvent.setup();
    vi.mocked(api.listJobs).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(<JobsTable canCreate />);
    expect(await screen.findByRole("heading", { name: "No jobs yet" })).toBeInTheDocument();
    const picker = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => {});
    await user.click(screen.getByRole("button", { name: "Upload job" }));
    // The button opens the file manager straight away; the sheet follows the files chosen.
    expect(picker).toHaveBeenCalledTimes(1);
    expect(router.replace).not.toHaveBeenCalled();
    picker.mockRestore();
  });

  it("says when the jobs could not be loaded", async () => {
    vi.mocked(api.listJobs).mockRejectedValue(new Error("offline"));
    renderAdmin(<JobsTable canCreate />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/couldn't be loaded/);
  });
});

describe("Upload job", () => {
  beforeEach(() => {
    vi.mocked(api.importJob).mockReset();
    vi.mocked(api.importJobText).mockReset();
    vi.mocked(api.getJob).mockReset();
  });

  it("opens the file manager from the header, then the sheet with the files chosen", async () => {
    const user = userEvent.setup();
    resetNavigation("/jobs", "status=open");
    vi.mocked(api.importJob).mockResolvedValue(
      job({ id: "j-9", reference: "JOB-0009", title: "backend", description_status: "parsing" }),
    );
    vi.mocked(api.getJob).mockResolvedValue(job({ id: "j-9", description_status: "parsing" }));
    renderAdmin(
      <>
        <UploadJobsButton />
        <UploadJobsSheet />
      </>,
    );
    const picker = vi.spyOn(HTMLInputElement.prototype, "click");
    await user.click(screen.getByRole("button", { name: "Upload job" }));
    expect(picker).toHaveBeenCalledTimes(1);
    expect(router.replace).not.toHaveBeenCalled();
    picker.mockRestore();

    await user.upload(screen.getByLabelText("Job description files to upload"), [
      new File(["%PDF"], "backend.pdf", { type: "application/pdf" }),
    ]);
    expect(router.replace).toHaveBeenCalledWith("/jobs?status=open&upload=1", { scroll: false });
    await waitFor(() => expect(api.importJob).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.importJob).mock.calls[0]?.[0].name).toBe("backend.pdf");
  });

  it("sends nothing when the file manager is closed without a choice", async () => {
    const user = userEvent.setup();
    resetNavigation("/jobs");
    renderAdmin(
      <>
        <UploadJobsButton />
        <UploadJobsSheet />
      </>,
    );
    await user.upload(screen.getByLabelText("Job description files to upload"), []);
    expect(router.replace).not.toHaveBeenCalled();
    expect(api.importJob).not.toHaveBeenCalled();
  });

  it("makes one job per file and follows each until it is read", async () => {
    const user = userEvent.setup();
    resetNavigation("/jobs", "upload=1");
    vi.mocked(api.importJob).mockImplementation(async (file) =>
      file.name === "notes.txt"
        ? Promise.reject(
            new ApiProblem({
              type: "about:blank",
              title: "Unsupported file",
              status: 415,
              code: "unsupported-type",
            }),
          )
        : job({
            id: "j-9",
            reference: "JOB-0009",
            title: "backend",
            description_status: "parsing",
          }),
    );
    vi.mocked(api.getJob).mockResolvedValue(
      job({ id: "j-9", title: "Senior Backend Engineer", description_status: "parsed" }),
    );
    renderAdmin(<UploadJobsSheet />);

    const dialog = await screen.findByRole("dialog", { name: "New jobs" });
    await user.upload(within(dialog).getByLabelText("Choose files"), [
      new File(["%PDF"], "backend.pdf", { type: "application/pdf" }),
      new File(["MZ"], "notes.txt", { type: "text/plain" }),
    ]);
    await waitFor(() => expect(api.importJob).toHaveBeenCalledTimes(2));
    const keys = vi.mocked(api.importJob).mock.calls.map(([, key]) => key);
    expect(new Set(keys).size).toBe(2);
    expect(
      await within(dialog).findByText("Not sent: this isn't a kind of file we read"),
    ).toBeInTheDocument();
    const opened = await within(dialog).findByRole(
      "link",
      { name: "Open Senior Backend Engineer" },
      { timeout: 5_000 },
    );
    expect(opened).toHaveAttribute("href", "/jobs/j-9");
  });
});

describe("Paste a job description", () => {
  beforeEach(() => {
    vi.mocked(api.importJobText).mockReset();
    vi.mocked(api.getJob).mockReset();
  });

  it("opens the sheet ready to paste", async () => {
    const user = userEvent.setup();
    resetNavigation("/jobs", "status=open");
    renderAdmin(<PasteJobButton />);
    await user.click(screen.getByRole("button", { name: "Paste description" }));
    expect(router.replace).toHaveBeenCalledWith("/jobs?status=open&upload=paste", {
      scroll: false,
    });
  });

  it("makes a job from the pasted text and follows it until it is read", async () => {
    const user = userEvent.setup();
    resetNavigation("/jobs", "upload=paste");
    vi.mocked(api.importJobText).mockResolvedValue(
      job({ id: "j-9", title: "Senior Backend Engineer", description_status: "parsing" }),
    );
    vi.mocked(api.getJob).mockResolvedValue(
      job({ id: "j-9", title: "Senior Backend Engineer", description_status: "parsed" }),
    );
    renderAdmin(<UploadJobsSheet />);
    const dialog = await screen.findByRole("dialog", { name: "New jobs" });
    expect(within(dialog).getByRole("radio", { name: "Paste text" })).toBeChecked();
    const text = within(dialog).getByLabelText("Job description");
    await user.type(text, "Senior Backend Engineer{Enter}{Enter}Python, Kafka, five years");
    await user.click(within(dialog).getByRole("button", { name: "Create job" }));
    await waitFor(() => expect(api.importJobText).toHaveBeenCalledTimes(1));
    const [sent, key] = vi.mocked(api.importJobText).mock.calls[0] ?? [];
    expect(sent).toBe("Senior Backend Engineer\n\nPython, Kafka, five years");
    expect(key).toEqual(expect.any(String));
    // The box empties for the next description; the job is followed in the list.
    expect(text).toHaveValue("");
    expect(
      await within(dialog).findByRole("link", { name: "Open Senior Backend Engineer" }),
    ).toHaveAttribute("href", "/jobs/j-9");
  });

  it("asks for the text before sending, and says why text was refused", async () => {
    const user = userEvent.setup();
    resetNavigation("/jobs", "upload=paste");
    vi.mocked(api.importJobText).mockRejectedValue(
      new ApiProblem({
        type: "about:blank",
        title: "Use at most 100,000 characters",
        status: 422,
        code: "too-long",
      }),
    );
    renderAdmin(<UploadJobsSheet />);
    const dialog = await screen.findByRole("dialog", { name: "New jobs" });
    await user.click(within(dialog).getByRole("button", { name: "Create job" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Paste the job description first.");
    expect(api.importJobText).not.toHaveBeenCalled();
    await user.type(within(dialog).getByLabelText("Job description"), "Backend engineer");
    await user.click(within(dialog).getByRole("button", { name: "Create job" }));
    expect(
      await within(dialog).findByText("Not sent: the text is longer than 100,000 characters"),
    ).toBeInTheDocument();
  });

  it("switches between files and pasted text in the address", async () => {
    const user = userEvent.setup();
    resetNavigation("/jobs", "upload=1");
    renderAdmin(<UploadJobsSheet />);
    const dialog = await screen.findByRole("dialog", { name: "New jobs" });
    expect(within(dialog).getByRole("radio", { name: "Upload files" })).toBeChecked();
    expect(within(dialog).getByLabelText("Choose files")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: "Paste text" }));
    expect(router.replace).toHaveBeenCalledWith("/jobs?upload=paste", { scroll: false });
  });
});
