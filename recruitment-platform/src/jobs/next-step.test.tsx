import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as interviews from "@/interviews/assigned-api";
import * as screening from "@/screening/api";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import { NextStep, nextStep } from "./next-step";
import { job } from "./test-data";

vi.mock("@/screening/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/screening/api")>()),
  getScreeningSummary: vi.fn(),
}));
vi.mock("@/interviews/assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/assigned-api")>()),
  getDashboard: vi.fn(),
}));

const ALL = { rank: true, schedule: true, decide: true };
const STANDING = {
  status: "open",
  resumes: 40,
  interviews: 0,
  awaiting: 0,
  eligible: 0,
  unranked: 0,
} as const;

describe("nextStep", () => {
  it("names the work furthest along first", () => {
    const busy = { ...STANDING, awaiting: 3, eligible: 29, unranked: 12 };
    expect(nextStep(busy, ALL)).toEqual({ step: "decide", count: 3 });
    expect(nextStep({ ...busy, awaiting: 0 }, ALL)).toEqual({ step: "schedule", count: 29 });
    expect(nextStep({ ...busy, awaiting: 0, interviews: 4 }, ALL)).toEqual({
      step: "rank",
      count: 12,
    });
    expect(nextStep({ ...STANDING, resumes: 0 }, ALL)).toEqual({ step: "upload", count: 0 });
    expect(nextStep({ ...STANDING, interviews: 4 }, ALL)).toBeNull();
  });

  it("offers only what the reader may do", () => {
    const busy = { ...STANDING, awaiting: 3, eligible: 29, unranked: 12 };
    expect(nextStep(busy, { ...ALL, decide: false })?.step).toBe("schedule");
    expect(nextStep(busy, { rank: true, schedule: false, decide: false })?.step).toBe("rank");
    expect(nextStep(busy, { rank: false, schedule: false, decide: false })).toBeNull();
    expect(
      nextStep({ ...STANDING, resumes: 0 }, { rank: false, schedule: true, decide: true }),
    ).toBeNull();
  });

  it("leaves only decisions once the job is closed", () => {
    for (const status of ["closed", "archived"] as const) {
      const over = { ...STANDING, status, eligible: 29, unranked: 12 };
      expect(nextStep(over, ALL)).toBeNull();
      expect(nextStep({ ...over, awaiting: 1 }, ALL)?.step).toBe("decide");
    }
  });
});

describe("NextStep", () => {
  beforeEach(() => {
    resetNavigation("/jobs/j-1");
    vi.mocked(screening.getScreeningSummary).mockReset();
    vi.mocked(interviews.getDashboard).mockReset();
  });

  it("says what waits on this job and opens it", async () => {
    vi.mocked(screening.getScreeningSummary).mockResolvedValue({
      unranked: 0,
      buckets: { eligible: 29 },
    } as unknown as screening.ScreeningSummary);
    vi.mocked(interviews.getDashboard).mockResolvedValue({
      pending_reviews: 0,
    } as unknown as interviews.DashboardSummary);
    renderAdmin(
      <NextStep job={job({ status: "open", resumes: 40, ranked: 40 })} may={ALL} canSeeRanking />,
    );
    expect(await screen.findByText("29 eligible, none invited to an interview yet.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Schedule interviews" })).toHaveAttribute(
      "href",
      "/jobs/j-1?tab=ranking&bucket=eligible",
    );
    expect(interviews.getDashboard).toHaveBeenCalledWith({ job: "j-1" });
  });

  it("asks for nothing the reader can't see, and stays silent when a count fails", async () => {
    vi.mocked(screening.getScreeningSummary).mockRejectedValue(new Error("offline"));
    const { container } = renderAdmin(
      <NextStep
        job={job({ status: "open", resumes: 40 })}
        may={{ rank: true, schedule: false, decide: false }}
        canSeeRanking
      />,
    );
    await waitFor(() => expect(screening.getScreeningSummary).toHaveBeenCalled());
    expect(interviews.getDashboard).not.toHaveBeenCalled();
    expect(container.querySelector("a")).toBeNull();
  });
});
