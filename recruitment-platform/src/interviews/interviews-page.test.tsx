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
  vi.mocked(api.listInterviews).mockReset().mockResolvedValue({ items: [], next_cursor: null });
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
    const views = screen.getByRole("group", { name: "Show interviews" });
    expect(within(views).getByRole("button", { name: "Awaiting decision 2" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(api.listInterviews).toHaveBeenCalledWith({
      status_group: "awaiting",
      cursor: null,
      limit: 25,
    });
    expect(await screen.findByText("Nothing awaits a decision")).toBeVisible();
  });

  it("switches to every interview and keeps the view in the address", async () => {
    resetNavigation("/interviews", "job=j-1");
    show();
    await userEvent.click(await screen.findByRole("button", { name: "All interviews" }));
    expect(router.replace).toHaveBeenCalledWith("/interviews?job=j-1&view=all", { scroll: false });
  });

  it("shows every interview, and no switch, to a reader who may not decide", async () => {
    resetNavigation("/interviews", "");
    show({ canReview: false });
    await waitFor(() =>
      expect(api.listInterviews).toHaveBeenCalledWith({ cursor: null, limit: 25 }),
    );
    expect(screen.queryByRole("group", { name: "Show interviews" })).toBeNull();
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
    resetNavigation("/interviews", "job=j-1&view=all");
    show();
    expect(await screen.findByRole("button", { name: "Job: Backend Engineer" })).toBeVisible();
    await waitFor(() => expect(api.getDashboard).toHaveBeenCalledWith({ job: "j-1" }));
    await waitFor(() =>
      expect(api.listInterviews).toHaveBeenCalledWith({ job_id: "j-1", cursor: null, limit: 25 }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Job: Backend Engineer" }));
    await userEvent.click(await screen.findByRole("button", { name: "All jobs" }));
    expect(router.replace).toHaveBeenCalledWith("/interviews?view=all", { scroll: false });
  });

  it("leaves the figures out for a reader who may not see them", async () => {
    resetNavigation("/interviews", "");
    show({ canSeeFigures: false });
    expect(await screen.findByText("Nothing awaits a decision")).toBeVisible();
    expect(screen.queryByLabelText("Interviews at a glance")).toBeNull();
    expect(api.getDashboard).not.toHaveBeenCalled();
  });
});
