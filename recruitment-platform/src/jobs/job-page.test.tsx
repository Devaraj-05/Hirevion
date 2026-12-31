import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as interviews from "@/interviews/assigned-api";
import * as recruiters from "@/recruiters/api";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { JobPage } from "./job-page";
import { job } from "./test-data";

vi.mock("@/candidates/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/candidates/api")>()),
  listResumes: vi.fn(async () => ({ items: [], next_cursor: null })),
  getResumeSummary: vi.fn(async () => ({ files: 0, resumes: 0, ready: 0, reading: 0, failed: 0 })),
}));

vi.mock("@/interviews/assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/assigned-api")>()),
  listInterviews: vi.fn(),
}));

vi.mock("@/recruiters/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/recruiters/api")>()),
  activeRecruiters: vi.fn(),
}));

vi.setConfig({ testTimeout: 15_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getJob: vi.fn(),
  setJobStatus: vi.fn(),
  updateJob: vi.fn(),
  getJobChoices: vi.fn(),
  getDescription: vi.fn(),
  getMustHaves: vi.fn(),
}));

const FEW_GATES: api.MustHaves = {
  limit: 5,
  checked: 0,
  turned_away: 0,
  warnings: [],
  items: [],
};

beforeEach(() => {
  resetNavigation("/jobs/j-1");
  vi.mocked(api.getJobChoices).mockResolvedValue({
    departments: [],
    teams: [],
    people: [],
    interview_templates: [],
  });
  vi.mocked(api.getDescription).mockResolvedValue(null);
  vi.mocked(api.getMustHaves).mockResolvedValue(FEW_GATES);
});

describe("JobPage", () => {
  it("shows the job and only the status moves allowed from its status", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJob).mockResolvedValue(job({ status: "open" }));
    vi.mocked(api.setJobStatus).mockResolvedValue(job({ status: "paused" }));
    renderAdmin(<JobPage id="j-1" canEdit />);

    expect(await screen.findByRole("heading", { name: "Backend Engineer" })).toBeInTheDocument();
    expect(screen.getByText("JOB-0001")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open job" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive…" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Pause" }));
    await waitFor(() => expect(api.setJobStatus).toHaveBeenCalledWith("j-1", "paused"));
    expect(await screen.findByRole("button", { name: "Resume" })).toBeInTheDocument();
  });

  it("explains what an incomplete job needs before it can open", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJob).mockResolvedValue(job({ status: "draft" }));
    vi.mocked(api.setJobStatus).mockRejectedValue(
      new ApiProblem({
        type: "about:blank",
        status: 422,
        code: "job-incomplete",
        title: "Add what an open job needs first",
        detail: "description, required skills",
      }),
    );
    renderAdmin(<JobPage id="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Open job" }));
    expect(
      await screen.findByText(/give it a title, a description and at least one required skill/),
    ).toBeInTheDocument();
  });

  it("shows gates that would turn too many away before the job is opened", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJob).mockResolvedValue(job({ status: "draft" }));
    vi.mocked(api.setJobStatus)
      .mockReset()
      .mockResolvedValue(job({ status: "open" }));
    vi.mocked(api.getMustHaves).mockResolvedValue({
      ...FEW_GATES,
      warnings: ["too_many"],
      items: ["Python", "Kafka", "Rust", "Go", "Scala", "SQL"].map((label) => ({
        key: label,
        kind: "skill",
        label,
        on_fail: "not_eligible",
        failed: 0,
        alone: 0,
      })),
    });
    renderAdmin(<JobPage id="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Open job" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Open Backend Engineer with these gates?",
    });
    expect(dialog).toHaveTextContent("6 gates are too many");
    expect(api.setJobStatus).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Open anyway" }));
    await waitFor(() => expect(api.setJobStatus).toHaveBeenCalledWith("j-1", "open"));
  });

  it("opens the job at once when the gates are fine, or can't be read", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJob).mockResolvedValue(job({ status: "draft" }));
    vi.mocked(api.setJobStatus)
      .mockReset()
      .mockResolvedValue(job({ status: "open" }));
    vi.mocked(api.getMustHaves).mockRejectedValue(new Error("offline"));
    renderAdmin(<JobPage id="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Open job" }));
    await waitFor(() => expect(api.setJobStatus).toHaveBeenCalledWith("j-1", "open"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("offers no status moves to someone who can only view", async () => {
    vi.mocked(api.getJob).mockResolvedValue(job({ status: "open" }));
    renderAdmin(<JobPage id="j-1" canEdit={false} />);
    await screen.findByRole("heading", { name: "Backend Engineer" });
    expect(screen.queryByRole("button", { name: "Pause" })).not.toBeInTheDocument();
  });

  it("asks before closing, which cannot be undone", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJob).mockResolvedValue(job({ status: "open" }));
    vi.mocked(api.setJobStatus)
      .mockReset()
      .mockResolvedValue(job({ status: "closed" }));
    renderAdmin(<JobPage id="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Close job…" }));
    const dialog = await screen.findByRole("dialog", { name: "Close Backend Engineer?" });
    expect(dialog).toHaveTextContent("can't be reopened");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(api.setJobStatus).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Close job…" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Close job" }),
    );
    await waitFor(() => expect(api.setJobStatus).toHaveBeenCalledWith("j-1", "closed"));
  });

  it("asks before archiving, which cannot be undone", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJob).mockResolvedValue(job({ status: "closed" }));
    vi.mocked(api.setJobStatus).mockResolvedValue(job({ status: "archived" }));
    renderAdmin(<JobPage id="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Archive…" }));
    const dialog = await screen.findByRole("dialog", { name: "Archive Backend Engineer?" });
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(api.setJobStatus).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Archive…" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Archive job" }),
    );
    await waitFor(() => expect(api.setJobStatus).toHaveBeenCalledWith("j-1", "archived"));
  });

  it("shows where the job stands", async () => {
    vi.mocked(api.getJob).mockResolvedValue(
      job({ resumes: 40, ranked: 30, interviews: 6, completed: 2, selected: 1 }),
    );
    renderAdmin(<JobPage id="j-1" canEdit />);
    const strip = await screen.findByRole("group", { name: "Where this job stands" });
    expect(
      within(strip)
        .getAllByRole("definition")
        .map((value) => value.textContent),
    ).toEqual(["40", "30", "6", "2", "1"]);
  });

  it("keeps the tab in the URL", async () => {
    resetNavigation("/jobs/j-1", "tab=resumes");
    vi.mocked(api.getJob).mockResolvedValue(job());
    renderAdmin(<JobPage id="j-1" canEdit canViewCandidates />);
    const tabs = await screen.findByRole("navigation", { name: "Backend Engineer" });
    const links = within(tabs).getAllByRole("link");
    expect(links.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["Job Description", "/jobs/j-1"],
      ["Rounds", "/jobs/j-1?tab=rounds"],
      ["Resumes", "/jobs/j-1?tab=resumes"],
      ["Ranking", "/jobs/j-1?tab=ranking"],
      ["Messages", "/jobs/j-1?tab=messages"],
    ]);
    expect(within(tabs).getByRole("link", { name: "Resumes" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      await screen.findByText("Resumes you upload here are used only for this job."),
    ).toBeInTheDocument();
  });

  it("follows the job's interviews on a tab of its own", async () => {
    resetNavigation("/jobs/j-1", "tab=interviews");
    vi.mocked(api.getJob).mockResolvedValue(job());
    vi.mocked(interviews.listInterviews).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(<JobPage id="j-1" canEdit canViewCandidates canViewInterviews />);
    const tabs = await screen.findByRole("navigation", { name: "Backend Engineer" });
    expect(within(tabs).getByRole("link", { name: "Interviews" })).toHaveAttribute(
      "href",
      "/jobs/j-1?tab=interviews",
    );
    expect(within(tabs).getByRole("link", { name: "Interviews" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(await screen.findByText("No interviews for this job yet")).toBeInTheDocument();
    expect(interviews.listInterviews).toHaveBeenCalledWith(
      expect.objectContaining({ job_id: "j-1" }),
    );
  });

  it("lists the job's finished interviews on its Evaluation tab, each opening its evaluation", async () => {
    resetNavigation("/jobs/j-1", "tab=evaluation");
    vi.mocked(api.getJob).mockResolvedValue(job());
    vi.mocked(interviews.listInterviews).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(
      <JobPage id="j-1" canEdit canViewCandidates canViewInterviews canReviewInterviews />,
    );
    const tabs = await screen.findByRole("navigation", { name: "Backend Engineer" });
    expect(within(tabs).getByRole("link", { name: "Evaluation" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(await screen.findByText("No finished interviews yet")).toBeInTheDocument();
    expect(interviews.listInterviews).toHaveBeenCalledWith({
      job_id: "j-1",
      status_group: "finished",
      cursor: null,
      limit: 25,
    });
  });

  it("shows only the description and the rounds to someone who can't see candidates", async () => {
    resetNavigation("/jobs/j-1", "tab=ranking");
    vi.mocked(api.getJob).mockResolvedValue(job());
    renderAdmin(<JobPage id="j-1" canEdit={false} />);
    const tabs = await screen.findByRole("navigation", { name: "Backend Engineer" });
    expect(
      within(tabs)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Job Description", "Rounds"]);
    expect(screen.queryByRole("button", { name: "Edit details" })).not.toBeInTheDocument();
  });

  it("edits the details, sending only what changed", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJob).mockResolvedValue(job({ experience_min: 3 }));
    vi.mocked(api.updateJob).mockResolvedValue(job({ title: "Staff Engineer" }));
    renderAdmin(<JobPage id="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Edit details" }));
    const sheet = await screen.findByRole("dialog", { name: "Edit details" });
    const title = within(sheet).getByLabelText("Title");
    await user.clear(title);
    await user.type(title, "Staff Engineer");
    const maximum = within(sheet).getByLabelText("Maximum experience (years)");
    await user.type(maximum, "1");
    await user.click(within(sheet).getByRole("button", { name: "Save changes" }));
    expect(await within(sheet).findByRole("alert")).toHaveTextContent(
      "The maximum can't be below the minimum.",
    );
    await user.clear(maximum);
    await user.type(maximum, "6");
    await user.click(within(sheet).getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(api.updateJob).toHaveBeenCalledWith("j-1", {
        title: "Staff Engineer",
        experience_max: 6,
      }),
    );
  });

  const ADMIN = { id: "u-admin", name: "Olivia Admin" };
  const active = [
    { id: "u-asha", name: "Asha Rao", open_jobs: 2 },
    { id: "u-dev", name: "Dev Patel", open_jobs: 1 },
  ] as recruiters.Recruiter[];

  it("lets the admin give the job to another recruiter", async () => {
    const user = userEvent.setup();
    vi.mocked(recruiters.activeRecruiters).mockResolvedValue(active);
    vi.mocked(api.getJob).mockResolvedValue(job());
    vi.mocked(api.updateJob).mockResolvedValue(
      job({ recruiter_id: "u-dev", recruiter_name: "Dev Patel" }),
    );
    renderAdmin(<JobPage id="j-1" canEdit admin={ADMIN} />);
    await user.click(await screen.findByRole("button", { name: "Edit details" }));
    const sheet = await screen.findByRole("dialog", { name: "Edit details" });
    await within(sheet).findByRole("option", { name: "Dev Patel (1 open job)" });
    const select = within(sheet).getByRole("combobox", { name: "Recruiter" });
    // The one it has now is chosen, and offered once.
    expect(select).toHaveDisplayValue("Asha Rao");
    expect(
      within(select)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Asha Rao", "You (Olivia Admin)", "Dev Patel (1 open job)"]);
    expect(within(sheet).queryByText(/interviews on this job/)).toBeNull();

    await user.selectOptions(select, "u-dev");
    expect(select).toHaveAccessibleDescription(
      "The interviews on this job go to Dev Patel too. Candidates assigned to Asha Rao by name stay with Asha Rao.",
    );
    await user.click(within(sheet).getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(api.updateJob).toHaveBeenLastCalledWith("j-1", { recruiter_id: "u-dev" }),
    );
    expect(await screen.findByText("Recruiter: Dev Patel")).toBeVisible();
  });

  it("says when the job has no recruiter, and when the others can't be loaded", async () => {
    const user = userEvent.setup();
    vi.mocked(recruiters.activeRecruiters).mockRejectedValue(new Error("offline"));
    vi.mocked(api.getJob).mockResolvedValue(job({ recruiter_id: null, recruiter_name: null }));
    renderAdmin(<JobPage id="j-1" canEdit admin={ADMIN} />);
    await user.click(await screen.findByRole("button", { name: "Edit details" }));
    const sheet = await screen.findByRole("dialog", { name: "Edit details" });
    expect(within(sheet).getByRole("combobox", { name: "Recruiter" })).toHaveDisplayValue(
      "No recruiter",
    );
    expect(await within(sheet).findByRole("alert")).toHaveTextContent(
      "The other recruiters couldn't be loaded.",
    );
    // Taking it on themselves still works; nobody's interviews move, so nothing says they do.
    await user.selectOptions(within(sheet).getByRole("combobox", { name: "Recruiter" }), "u-admin");
    expect(within(sheet).queryByText(/interviews on this job/)).toBeNull();
  });

  it("offers a recruiter no way to give the job away", async () => {
    const user = userEvent.setup();
    vi.mocked(recruiters.activeRecruiters).mockClear();
    vi.mocked(api.getJob).mockResolvedValue(job());
    renderAdmin(<JobPage id="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Edit details" }));
    const sheet = await screen.findByRole("dialog", { name: "Edit details" });
    expect(within(sheet).queryByRole("combobox", { name: "Recruiter" })).toBeNull();
    // The list of recruiters is the admin's to read: it isn't asked for.
    expect(recruiters.activeRecruiters).not.toHaveBeenCalled();
  });
});
