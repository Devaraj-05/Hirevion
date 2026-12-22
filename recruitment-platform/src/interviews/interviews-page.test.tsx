import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as jobs from "@/jobs/api";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./assigned-api";
import { InterviewsOverview } from "./interviews-page";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./assigned-api")>()),
  listInterviews: vi.fn(),
  getDashboard: vi.fn(),
}));
vi.mock("@/jobs/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/jobs/api")>()),
  listJobs: vi.fn(),
  getJob: vi.fn(),
}));

const BACKEND = {
  id: "j-1",
  reference: "JOB-0001",
  title: "Backend Engineer",
  status: "open",
} as jobs.JobSummary;
const DATA = { ...BACKEND, id: "j-2", reference: "JOB-0002", title: "Data Engineer" };

const REVA: api.InterviewSummary = {
  id: "iv-1",
  reference: "IV-0001",
  status: "evaluated",
  candidate: { id: "c-1", name: "Reva Dubey" },
  candidate_email: "reva@example.test",
  job_id: "j-1",
  job_title: "Backend Engineer",
  application_id: "a-1",
  template_id: "t-1",
  template_version: 1,
  starts_at: "2026-12-06T04:00:00Z",
  expires_at: "2026-12-07T04:00:00Z",
  timezone: "Asia/Kolkata",
  duration_minutes: 30,
  proctoring_level: "standard",
  third_eye: "optional",
  created_at: "2026-12-05T00:00:00Z",
  updated_at: "2026-12-06T05:02:00Z",
  hiring_status: "interview_completed",
  result_choices: ["selected", "rejected", "on_hold", "additional_review"],
  overall_score: 6.8,
};

function figures(overrides: Partial<api.DashboardSummary> = {}): api.DashboardSummary {
  return {
    interviews_scheduled: 3,
    live_interviews: 1,
    completed_interviews: 4,
    pending_reviews: 2,
    selected: 1,
    rejected: 2,
    ...overrides,
  };
}

function show(props: Partial<Parameters<typeof InterviewsOverview>[0]> = {}) {
  renderAdmin(<InterviewsOverview canSeeFigures canManage canReview {...props} />);
}

beforeEach(() => {
  vi.mocked(api.getDashboard).mockReset().mockResolvedValue(figures());
  vi.mocked(api.listInterviews)
    .mockReset()
    .mockResolvedValue({ items: [REVA], next_cursor: null });
  vi.mocked(jobs.listJobs)
    .mockReset()
    .mockResolvedValue({ items: [BACKEND, DATA], next_cursor: null });
  vi.mocked(jobs.getJob)
    .mockReset()
    .mockResolvedValue(BACKEND as unknown as jobs.Job);
});

describe("InterviewsOverview", () => {
  it("opens on the interviews awaiting a decision, across all the reader's jobs", async () => {
    resetNavigation("/interviews", "");
    show();
    const glance = await screen.findByLabelText("Interviews at a glance");
    await waitFor(() =>
      expect(glance).toHaveTextContent("Scheduled3In progress1Completed4Selected1Rejected2"),
    );
    expect(api.getDashboard).toHaveBeenCalledWith({});
    const views = screen.getByRole("navigation", { name: "Interviews to show" });
    expect(
      within(views)
        .getAllByRole("link")
        .map((link) => [link.textContent, link.getAttribute("href")]),
    ).toEqual([
      ["Awaiting decision (2)", "/interviews"],
      ["All interviews", "/interviews?view=all"],
    ]);
    expect(within(views).getByRole("link", { name: "Awaiting decision (2)" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(api.listInterviews).toHaveBeenCalledWith({
      status_group: "awaiting",
      cursor: null,
      limit: 25,
    });
    const link = await screen.findByRole("link", { name: "Reva Dubey" });
    expect(link).toHaveAttribute("href", "/evaluation?job=j-1&interview=iv-1&queue=all");
    const row = link.closest("tr");
    expect(row).toHaveTextContent("Backend Engineer");
    expect(row).toHaveTextContent("6.8");
    // The result is given where the evidence is: the queue only shows it.
    expect(within(row as HTMLElement).queryByRole("button")).toBeNull();
  });

  it("says when nothing awaits a decision, and leads to every interview", async () => {
    resetNavigation("/interviews", "job=j-1");
    vi.mocked(api.listInterviews).mockResolvedValue({ items: [], next_cursor: null });
    show();
    expect(await screen.findByText("Nothing is waiting for your decision")).toBeVisible();
    expect(screen.getByRole("link", { name: "See all interviews" })).toHaveAttribute(
      "href",
      "/interviews?job=j-1&view=all",
    );
  });

  it("lists every interview when asked, and keeps that view when a job is chosen", async () => {
    resetNavigation("/interviews", "view=all");
    show();
    await waitFor(() =>
      expect(api.listInterviews).toHaveBeenCalledWith({ cursor: null, limit: 25 }),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Job: All jobs" }));
    const options = await screen.findByRole("group", { name: "Jobs" });
    await userEvent.click(within(options).getByRole("button", { name: /Data Engineer/ }));
    expect(router.replace).toHaveBeenCalledWith("/interviews?job=j-2&view=all", { scroll: false });
  });

  it("has no queue for a reader who can't open evaluations", async () => {
    resetNavigation("/interviews", "");
    show({ canReview: false });
    await waitFor(() =>
      expect(api.listInterviews).toHaveBeenCalledWith({ cursor: null, limit: 25 }),
    );
    expect(screen.queryByRole("navigation", { name: "Interviews to show" })).toBeNull();
  });

  it("finds a job by searching and keeps it in the address", async () => {
    resetNavigation("/interviews", "");
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Job: All jobs" }));
    const search = await screen.findByRole("searchbox", { name: "Search jobs" });
    await userEvent.type(search, "data");
    await waitFor(() => expect(jobs.listJobs).toHaveBeenLastCalledWith({ q: "data", limit: 20 }));
    const options = await screen.findByRole("group", { name: "Jobs" });
    await userEvent.click(within(options).getByRole("button", { name: /Data Engineer/ }));
    expect(router.replace).toHaveBeenCalledWith("/interviews?job=j-2", { scroll: false });
  });

  it("shows the chosen job's figures and its candidates, and goes back to all jobs", async () => {
    resetNavigation("/interviews", "job=j-1");
    show();
    expect(await screen.findByRole("button", { name: "Job: Backend Engineer" })).toBeVisible();
    await waitFor(() => expect(api.getDashboard).toHaveBeenCalledWith({ job: "j-1" }));
    await waitFor(() =>
      expect(api.listInterviews).toHaveBeenCalledWith({
        job_id: "j-1",
        status_group: "awaiting",
        cursor: null,
        limit: 25,
      }),
    );
    expect(await screen.findByRole("link", { name: "Reva Dubey" })).toHaveAttribute(
      "href",
      "/evaluation?job=j-1&interview=iv-1&queue=job",
    );
    await userEvent.click(screen.getByRole("button", { name: "Job: Backend Engineer" }));
    await userEvent.click(await screen.findByRole("button", { name: "All jobs" }));
    expect(router.replace).toHaveBeenCalledWith("/interviews", { scroll: false });
  });

  it("leaves the figures out for a reader who may not see them", async () => {
    resetNavigation("/interviews", "");
    show({ canSeeFigures: false });
    expect(await screen.findByRole("link", { name: "Awaiting decision" })).toBeVisible();
    expect(screen.queryByLabelText("Interviews at a glance")).toBeNull();
    expect(api.getDashboard).not.toHaveBeenCalled();
  });
});
