import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as defaultsApi from "@/interviews/api";
import * as assignApi from "@/interviews/assigned-api";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { RankingTab } from "./ranking-tab";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getScreeningSummary: vi.fn(),
  listScreeningResults: vi.fn(),
  getApplicationScreening: vi.fn(),
  rankResumes: vi.fn(),
}));
vi.mock("@/interviews/assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/assigned-api")>()),
  assignInterviews: vi.fn(),
}));
vi.mock("@/interviews/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/api")>()),
  getInterviewDefaults: vi.fn(),
}));

function ranked(overrides: Partial<api.RankedApplication>): api.RankedApplication {
  return {
    application_id: "a-1",
    rank: 1,
    stage: "ranked",
    score: 88,
    candidate: {
      id: "c-1",
      name: "Asha Rao",
      headline: "Backend Engineer",
      location: null,
      flags: {},
    },
    skill_match: {
      required_score: 67,
      matched_required: ["Python", "SQL"],
      missing_required: ["Kafka"],
    },
    experience: { score: 90 },
    knockouts: [],
    semantic_similarity: 0.8,
    blind: true,
    recruiter_id: null,
    hiring_manager_id: null,
    screened_at: "2026-12-05T00:00:00Z",
    interview_status: "invited",
    ...overrides,
  };
}

const RAVI = ranked({
  application_id: "a-2",
  rank: 2,
  score: 41,
  candidate: { id: "c-2", name: "Ravi Kumar", headline: null, location: null, flags: {} },
  skill_match: { required_score: 100, matched_required: ["Python"], missing_required: [] },
  knockouts: ["Missing required skills: Kubernetes"],
  interview_status: null,
});

function summary(overrides: Partial<api.ScreeningSummary> = {}): api.ScreeningSummary {
  return {
    applications: 30,
    screened: 2,
    waiting: 28,
    unranked: 26,
    stages: { ranked: 2, parsed: 26, uploaded: 2 },
    ...overrides,
  };
}

beforeEach(() => {
  resetNavigation("/jobs/j-1", "tab=ranking");
  vi.mocked(api.getScreeningSummary).mockResolvedValue(summary());
  vi.mocked(api.listScreeningResults).mockResolvedValue({
    items: [ranked({}), RAVI],
    next_cursor: null,
  });
  vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue({
    duration_minutes: 45,
  } as defaultsApi.InterviewDefaults);
});

describe("RankingTab", () => {
  it("shows where the ranking stands", async () => {
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const glance = await screen.findByLabelText("Ranking at a glance");
    expect(glance).toHaveTextContent("Resumes30Ranked2Unranked26");
    expect(screen.getByText("2 resumes are still being read.")).toBeInTheDocument();
  });

  it("ranks the number asked for, every unranked resume by default", async () => {
    const user = userEvent.setup();
    vi.mocked(api.rankResumes).mockResolvedValue(10);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const count = await screen.findByLabelText("Resumes to rank");
    expect(count).toHaveValue(26);
    expect(screen.getByText("of 26 resumes")).toBeInTheDocument();
    await user.clear(count);
    await user.type(count, "27");
    await user.click(screen.getByRole("button", { name: "Rank" }));
    expect(await screen.findByText("Enter a whole number from 1 to 26.")).toBeInTheDocument();
    expect(count).toHaveAttribute("aria-invalid", "true");
    expect(api.rankResumes).not.toHaveBeenCalled();
    await user.clear(count);
    await user.type(count, "10");
    await user.click(screen.getByRole("button", { name: "Rank" }));
    await waitFor(() => expect(api.rankResumes).toHaveBeenCalledWith("j-1", 10));
  });

  it("follows a run until every resume asked for is ranked", async () => {
    const user = userEvent.setup();
    vi.mocked(api.rankResumes).mockResolvedValue(10);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule pollMs={20} />);
    const count = await screen.findByLabelText("Resumes to rank");
    await user.clear(count);
    await user.type(count, "10");
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({ screened: 6, unranked: 21, stages: { ranked: 6, parsed: 21, review: 1 } }),
    );
    await user.click(screen.getByRole("button", { name: "Rank" }));
    // Four ranked and one given up on: five of ten done.
    expect(await screen.findByText("Ranking 5 of 10…")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Ranking progress" })).toHaveAttribute(
      "aria-valuenow",
      "5",
    );
    const before = vi.mocked(api.listScreeningResults).mock.calls.length;
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({ screened: 11, unranked: 16, stages: { ranked: 11, parsed: 16, review: 1 } }),
    );
    expect(await screen.findByText("10 resumes ranked.")).toBeInTheDocument();
    expect(vi.mocked(api.listScreeningResults).mock.calls.length).toBeGreaterThan(before);
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    expect(await screen.findByLabelText("Resumes to rank")).toHaveValue(16);
  });

  it("stops polling a run while its tab is hidden, and goes on when it is shown again", async () => {
    const user = userEvent.setup();
    vi.mocked(api.rankResumes).mockResolvedValue(26);

    function Tabs() {
      const [active, setActive] = useState(true);
      return (
        <>
          <button type="button" onClick={() => setActive((previous) => !previous)}>
            toggle tab
          </button>
          <RankingTab jobId="j-1" canRank canSchedule pollMs={20} active={active} />
        </>
      );
    }

    renderAdmin(<Tabs />);
    await user.click(await screen.findByRole("button", { name: "Rank" }));
    expect(await screen.findByText("Ranking 0 of 26…")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "toggle tab" }));
    await new Promise((resolve) => setTimeout(resolve, 60)); // a poll already under way ends
    const hidden = vi.mocked(api.getScreeningSummary).mock.calls.length;
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(vi.mocked(api.getScreeningSummary).mock.calls.length).toBe(hidden);
    await user.click(screen.getByRole("button", { name: "toggle tab" }));
    await waitFor(() =>
      expect(vi.mocked(api.getScreeningSummary).mock.calls.length).toBeGreaterThan(hidden),
    );
  });

  it("lists the ranked candidates with their skills and interview", async () => {
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const table = await screen.findByRole("table", { name: "Ranked candidates for this job" });
    const [asha, ravi] = within(table).getAllByRole("row").slice(1);
    expect(asha).toHaveTextContent("Asha Rao");
    expect(asha).toHaveTextContent("2 of 3");
    expect(asha).toHaveTextContent("Missing Kafka");
    expect(asha).toHaveTextContent("Invited");
    expect(ravi).toHaveTextContent("1 of 1");
    expect(ravi).toHaveTextContent("Not scheduled");
    expect(ravi).toHaveTextContent("Flagged");
    expect(screen.queryByRole("button", { name: /Download/ })).not.toBeInTheDocument();
  });

  it("schedules the candidates chosen across pages", async () => {
    const user = userEvent.setup();
    vi.mocked(api.listScreeningResults).mockImplementation(async (_job, query = {}) =>
      query.cursor
        ? {
            items: [
              ranked({
                application_id: "a-3",
                rank: 26,
                candidate: {
                  id: "c-3",
                  name: "Meera Iyer",
                  headline: null,
                  location: null,
                  flags: {},
                },
                interview_status: null,
              }),
            ],
            next_cursor: null,
          }
        : { items: [ranked({}), RAVI], next_cursor: "page-2" },
    );
    vi.mocked(assignApi.assignInterviews).mockResolvedValue({ created: [], skipped: [] });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Select Asha Rao" }));
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(await screen.findByRole("checkbox", { name: "Select Meera Iyer" }));
    const bar = screen.getByRole("region", { name: "2 selected" });
    await user.click(within(bar).getByRole("button", { name: "Schedule interviews" }));
    const dialog = await screen.findByRole("dialog", { name: "Schedule 2 interviews" });
    await user.click(within(dialog).getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() =>
      expect(assignApi.assignInterviews).toHaveBeenCalledWith(
        expect.objectContaining({ application_ids: ["a-1", "a-3"] }),
      ),
    );
    await user.click(await within(dialog).findByRole("button", { name: "Done" }));
    expect(screen.queryByRole("region", { name: /selected/ })).not.toBeInTheDocument();
  });

  it("tells the dialog the job is a draft, so scheduling opens it first", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" jobStatus="draft" canOpenJob canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Select Asha Rao" }));
    const bar = screen.getByRole("region", { name: "1 selected" });
    await user.click(within(bar).getByRole("button", { name: "Schedule interviews" }));
    const dialog = await screen.findByRole("dialog", { name: "Schedule an interview" });
    expect(
      within(dialog).getByRole("button", { name: "Open job, schedule and invite" }),
    ).toBeInTheDocument();
  });

  it("selects a whole page, and clears it", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Select all on this page" }));
    const bar = screen.getByRole("region", { name: "2 selected" });
    await user.click(within(bar).getByRole("button", { name: "Clear" }));
    expect(screen.getByRole("checkbox", { name: "Select Asha Rao" })).not.toBeChecked();
  });

  it("offers neither ranking nor scheduling to a reader who may do neither", async () => {
    renderAdmin(<RankingTab jobId="j-1" canRank={false} canSchedule={false} />);
    await screen.findByRole("table", { name: "Ranked candidates for this job" });
    expect(screen.queryByLabelText("Resumes to rank")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("says when there is nothing to rank yet", async () => {
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({ applications: 0, screened: 0, waiting: 0, unranked: 0, stages: {} }),
    );
    vi.mocked(api.listScreeningResults).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    expect(
      await screen.findByText("No resumes yet. Upload them on the Resumes tab to rank them."),
    ).toBeInTheDocument();
    expect(screen.getByText("No ranked resumes yet")).toBeInTheDocument();
    expect(screen.queryByLabelText("Resumes to rank")).not.toBeInTheDocument();
  });

  it("says when every read resume is ranked", async () => {
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({ applications: 2, screened: 2, waiting: 0, unranked: 0, stages: { ranked: 2 } }),
    );
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    expect(await screen.findByText("Every read resume is ranked.")).toBeInTheDocument();
  });

  it("explains a ranking, and schedules that one candidate from it", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getApplicationScreening).mockResolvedValue({
      application_id: "a-1",
      job_id: "j-1",
      stage: "ranked",
      rank: 1,
      candidate: ranked({}).candidate,
      result: {
        id: "r-1",
        score: 88,
        factors: {
          required_skills: {
            score: 100,
            evidence: ["Python"],
            matched: ["Python"],
            supported: true,
          },
          projects: { score: 50, evidence: [], supported: false },
        },
        skill_match: {},
        experience: {},
        strengths: ["Payments experience"],
        concerns: [],
        missing: [],
        knockouts: [],
        semantic_similarity: 0.8,
        blind: true,
        job_version: 1,
        config_version: 1,
        prompt_version: "screening-assess-v1",
        model: "mock-llm",
        created_at: "2026-12-05T00:00:00Z",
      },
      history: [],
    });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("button", { name: /Asha Rao.*Explain the ranking/ }));
    const sheet = await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" });
    expect(within(sheet).getByText("From the resume: “Python”")).toBeInTheDocument();
    expect(within(sheet).getByText(/score capped/)).toBeInTheDocument();
    expect(within(sheet).getByText("Payments experience")).toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "Schedule interview" }));
    expect(
      await screen.findByRole("dialog", { name: "Schedule an interview" }),
    ).toBeInTheDocument();
  });

  it("says when a candidate's screening could not be loaded, not that there is none", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getApplicationScreening).mockRejectedValue(new Error("offline"));
    renderAdmin(<RankingTab jobId="j-1" canRank={false} canSchedule={false} />);
    await user.click(await screen.findByRole("button", { name: /Asha Rao.*Explain the ranking/ }));
    const sheet = await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" });
    expect(await within(sheet).findByRole("alert")).toHaveTextContent(/couldn't be loaded/);
    expect(within(sheet).queryByText("Not screened yet.")).not.toBeInTheDocument();
  });

  it("shows what happened to a candidate in words", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getApplicationScreening).mockResolvedValue({
      application_id: "a-1",
      job_id: "j-1",
      stage: "review",
      rank: null,
      candidate: ranked({}).candidate,
      result: null,
      history: [
        {
          from_stage: "parsed",
          to_stage: "review",
          action: "screening_failed",
          reason: "Screening could not be completed: review this candidate by hand",
          score: null,
          rank: null,
          override: false,
          actor_id: null,
          created_at: "2026-12-05T00:00:00Z",
        },
      ],
    });
    renderAdmin(<RankingTab jobId="j-1" canRank={false} canSchedule={false} />);
    await user.click(await screen.findByRole("button", { name: /Asha Rao.*Explain the ranking/ }));
    const sheet = await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" });
    expect(await within(sheet).findByText(/Screening could not be completed:/)).toBeInTheDocument();
    expect(within(sheet).queryByText(/screening_failed/)).not.toBeInTheDocument();
  });

  it("marks a result the AI read with the names shown", async () => {
    vi.mocked(api.listScreeningResults).mockResolvedValue({
      items: [ranked({ blind: false })],
      next_cursor: null,
    });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    expect(await screen.findByText("Names shown")).toBeInTheDocument();
  });
});
