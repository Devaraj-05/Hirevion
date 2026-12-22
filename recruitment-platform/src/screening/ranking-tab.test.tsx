import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as candidatesApi from "@/candidates/api";
import * as defaultsApi from "@/interviews/api";
import * as assignApi from "@/interviews/assigned-api";
import { resetNavigation, router } from "@/test/navigation";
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
  rankNext: vi.fn(),
  actOnApplications: vi.fn(),
  listUnranked: vi.fn(),
}));
vi.mock("@/candidates/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/candidates/api")>()),
  getResumePreview: vi.fn(),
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
    eligibility: null,
    bucket: null,
    match_category: null,
    scoring_version: 1,
    relevant_months: null,
    total_months: null,
    top_skills: [],
    gaps: [],
    suggested: false,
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

function unranked(id: string, name: string): api.UnrankedApplication {
  return {
    id,
    stage: "parsed",
    document_id: `d-${id}`,
    candidate: {
      id: `c-${id}`,
      name,
      email: null,
      location: null,
      headline: "Software Engineer",
      skills: ["Python", "React"],
      flags: {},
      created_at: "2026-12-10T10:00:00Z",
      updated_at: "2026-12-10T10:00:00Z",
    },
    created_at: "2026-12-10T10:00:00Z",
  };
}

const UNRANKED = [
  unranked("a-3", "Meera Iyer"),
  unranked("a-4", "Kiran Rao"),
  unranked("a-5", "Zoya Khan"),
];

function summary(overrides: Partial<api.ScreeningSummary> = {}): api.ScreeningSummary {
  return {
    applications: 30,
    screened: 2,
    waiting: 28,
    unranked: 26,
    stages: { ranked: 2, parsed: 26, uploaded: 2 },
    buckets: {},
    categories: {},
    suggested: 0,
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
  vi.mocked(api.listUnranked).mockResolvedValue({ items: UNRANKED, next_cursor: null });
  vi.mocked(api.rankResumes).mockReset();
  vi.mocked(api.rankNext).mockReset();
  vi.mocked(api.actOnApplications).mockReset();
  vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue({
    duration_minutes: 45,
  } as defaultsApi.InterviewDefaults);
});

const PREVIEW: candidatesApi.ResumePreview = {
  document_id: "d-1",
  filename: "resume.txt",
  content_type: "text/plain",
  candidate: null,
  page_count: 0,
  pages: [],
  next_page: null,
  text: "Python, PostgreSQL",
};

/** Opens the list of resumes to pick from by hand. */
async function pick(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Choose resumes yourself" }));
}

describe("RankingTab", () => {
  it("counts the ranked candidates once, on the control that shows them", async () => {
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({
        screened: 20,
        buckets: { eligible: 12, review: 5, not_eligible: 3 },
        categories: { strong: 3, good: 6, partial: 8, limited: 2, review: 1 },
      }),
    );
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const buckets = await screen.findByRole("group", { name: "Show candidates" });
    expect(await within(buckets).findByRole("button", { name: "All 20" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    for (const name of ["Eligible 12", "Needs review 5", "Not eligible 3"]) {
      expect(within(buckets).getByRole("button", { name })).toBeInTheDocument();
    }
    expect(screen.queryByLabelText("Ranking at a glance")).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Match categories" })).not.toBeInTheDocument();
    expect(screen.getByText("2 resumes are still being read.")).toBeInTheDocument();
  });

  it("finds people in the ranked list, and shows everyone again", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const search = await screen.findByRole("searchbox", { name: /Search ranked candidates/ });
    vi.mocked(api.listScreeningResults).mockResolvedValue({ items: [], next_cursor: null });
    await user.type(search, "  ravi {Enter}");
    await waitFor(() =>
      expect(api.listScreeningResults).toHaveBeenLastCalledWith(
        "j-1",
        expect.objectContaining({ q: "ravi" }),
      ),
    );
    expect(router.replace).toHaveBeenLastCalledWith("/jobs/j-1?tab=ranking&q=ravi", {
      scroll: false,
    });
    expect(await screen.findByText("Nobody ranked here matches “ravi”.")).toBeInTheDocument();
    await user.clear(screen.getByRole("searchbox", { name: /Search ranked candidates/ }));
    expect(router.replace).toHaveBeenLastCalledWith("/jobs/j-1?tab=ranking", { scroll: false });
  });

  it("shows one bucket at a time, keeping it in the URL", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({ screened: 20, buckets: { eligible: 12, review: 5, not_eligible: 3 } }),
    );
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("button", { name: "Eligible 12" }));
    await waitFor(() =>
      expect(api.listScreeningResults).toHaveBeenLastCalledWith(
        "j-1",
        expect.objectContaining({ bucket: "eligible" }),
      ),
    );
    expect(router.replace).toHaveBeenLastCalledWith("/jobs/j-1?tab=ranking&bucket=eligible", {
      scroll: false,
    });
  });

  it("sorts by the menu and shows the suggested shortlist alone", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.selectOptions(await screen.findByLabelText("Sort by"), "relevant_experience");
    await waitFor(() =>
      expect(api.listScreeningResults).toHaveBeenLastCalledWith(
        "j-1",
        expect.objectContaining({ sort: "relevant_experience" }),
      ),
    );
    await user.click(screen.getByRole("switch", { name: "Suggested shortlist only" }));
    await waitFor(() =>
      expect(api.listScreeningResults).toHaveBeenLastCalledWith(
        "j-1",
        expect.objectContaining({ sort: "relevant_experience", suggested: true }),
      ),
    );
    expect(router.replace).toHaveBeenLastCalledWith(
      "/jobs/j-1?tab=ranking&order=relevant_experience&suggested=1",
      { scroll: false },
    );
  });

  it("reads the bucket, the order and the shortlist filter from the URL", async () => {
    resetNavigation("/jobs/j-1", "tab=ranking&bucket=review&order=must_have&suggested=1");
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await waitFor(() =>
      expect(api.listScreeningResults).toHaveBeenCalledWith(
        "j-1",
        expect.objectContaining({ bucket: "review", sort: "must_have", suggested: true }),
      ),
    );
    expect(await screen.findByLabelText("Sort by")).toHaveValue("must_have");
    expect(screen.getByRole("switch", { name: "Suggested shortlist only" })).toBeChecked();
  });

  it("lists each candidate's category, eligibility, experience, skills and gaps", async () => {
    vi.mocked(api.listScreeningResults).mockResolvedValue({
      items: [
        ranked({
          scoring_version: 2,
          match_category: "good",
          bucket: "eligible",
          eligibility: "pass",
          relevant_months: 50,
          total_months: 72,
          top_skills: ["Python", "SQL"],
          gaps: ["Kafka"],
          suggested: true,
        }),
      ],
      next_cursor: null,
    });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const table = await screen.findByRole("table", { name: "Ranked candidates for this job" });
    const [asha] = within(table).getAllByRole("row").slice(1);
    for (const words of [
      "Good",
      "Eligible",
      "4.2 of 6 yrs",
      "Missing Kafka · Shows Python, SQL",
      "Suggested",
    ]) {
      expect(asha).toHaveTextContent(words);
    }
  });

  it("says when nobody falls in the bucket shown", async () => {
    resetNavigation("/jobs/j-1", "tab=ranking&bucket=not_eligible");
    vi.mocked(api.listScreeningResults).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    expect(await screen.findByText("No candidates here")).toBeInTheDocument();
  });

  it("opens the candidate the URL names", async () => {
    resetNavigation("/jobs/j-1", "tab=ranking&candidate=a-1");
    vi.mocked(api.getApplicationScreening).mockResolvedValue({
      application_id: "a-1",
      job_id: "j-1",
      stage: "ranked",
      rank: 1,
      document_id: "d-1",
      candidate: ranked({}).candidate,
      result: null,
      history: [],
    });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    expect(
      await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" }),
    ).toBeInTheDocument();
  });

  it("ranks the next so many, and nothing by itself", async () => {
    const user = userEvent.setup();
    vi.mocked(api.rankNext).mockResolvedValue(10);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const count = await screen.findByLabelText("Rank the next");
    expect(count).toHaveValue(25);
    expect(api.rankNext).not.toHaveBeenCalled();
    const rank = screen.getByRole("button", { name: "Rank" });
    for (const wrong of ["0", "27", "2.5"]) {
      await user.clear(count);
      await user.type(count, wrong);
      expect(count).toHaveAccessibleDescription("Enter a whole number from 1 to 26.");
      expect(rank).toBeDisabled();
    }
    await user.clear(count);
    await user.type(count, "10");
    await user.click(rank);
    expect(await screen.findByText("Ranking 0 of 10…")).toBeInTheDocument();
    expect(api.rankNext).toHaveBeenCalledWith("j-1", 10);
  });

  it("ranks all that are left at once, however many", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getScreeningSummary).mockResolvedValue(summary({ unranked: 1234 }));
    vi.mocked(api.rankNext).mockResolvedValue(1234);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("button", { name: "Rank all 1,234" }));
    await waitFor(() => expect(api.rankNext).toHaveBeenCalledWith("j-1", 1234));
  });

  it("opens a resume from the list to pick from", async () => {
    const user = userEvent.setup();
    vi.mocked(candidatesApi.getResumePreview).mockResolvedValue(PREVIEW);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await pick(user);
    await user.click(await screen.findByRole("button", { name: /Meera Iyer.*Open the resume/ }));
    expect(await screen.findByRole("dialog", { name: "Meera Iyer's resume" })).toBeInTheDocument();
    expect(candidatesApi.getResumePreview).toHaveBeenCalledWith("d-a-3", 1);
  });

  it("ranks only the resumes chosen", async () => {
    const user = userEvent.setup();
    vi.mocked(api.rankResumes).mockResolvedValue(2);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await pick(user);
    const table = await screen.findByRole("table", { name: "Resumes not ranked yet" });
    expect(within(table).getAllByRole("row").slice(1)).toHaveLength(3);
    const rank = screen.getByRole("button", { name: "Rank resumes" });
    expect(rank).toBeDisabled();
    expect(api.rankResumes).not.toHaveBeenCalled();
    await user.click(within(table).getByRole("checkbox", { name: "Choose Meera Iyer to rank" }));
    await user.click(within(table).getByRole("checkbox", { name: "Choose Zoya Khan to rank" }));
    await user.click(screen.getByRole("button", { name: "Rank 2 resumes" }));
    await waitFor(() => expect(api.rankResumes).toHaveBeenCalledWith("j-1", ["a-3", "a-5"]));
  });

  it("chooses a whole page of unranked resumes at once", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await pick(user);
    const table = await screen.findByRole("table", { name: "Resumes not ranked yet" });
    await user.click(
      within(table).getByRole("checkbox", { name: "Choose every resume on this page" }),
    );
    expect(screen.getByRole("button", { name: "Rank 3 resumes" })).toBeEnabled();
  });

  it("follows a run until every resume asked for is ranked", async () => {
    const user = userEvent.setup();
    vi.mocked(api.rankResumes).mockResolvedValue(10);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule pollMs={20} />);
    await pick(user);
    const table = await screen.findByRole("table", { name: "Resumes not ranked yet" });
    await user.click(
      within(table).getByRole("checkbox", { name: "Choose every resume on this page" }),
    );
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({ screened: 6, unranked: 21, stages: { ranked: 6, parsed: 21, review: 1 } }),
    );
    await user.click(screen.getByRole("button", { name: "Rank 3 resumes" }));
    // Four ranked and one given up on: five of ten done.
    expect(await screen.findByText("Ranking 5 of 10…")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Ranking progress" })).toHaveAttribute(
      "aria-valuenow",
      "5",
    );
    const before = vi.mocked(api.listScreeningResults).mock.calls.length;
    const listed = vi.mocked(api.listUnranked).mock.calls.length;
    vi.mocked(api.listUnranked).mockResolvedValue({
      items: [unranked("a-4", "Kiran Rao")],
      next_cursor: null,
    });
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({ screened: 11, unranked: 16, stages: { ranked: 11, parsed: 16, review: 1 } }),
    );
    expect(await screen.findByText("10 resumes ranked.")).toBeInTheDocument();
    expect(vi.mocked(api.listScreeningResults).mock.calls.length).toBeGreaterThan(before);
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    await pick(user);
    await waitFor(() =>
      expect(vi.mocked(api.listUnranked).mock.calls.length).toBeGreaterThan(listed),
    );
    const left = await screen.findByRole("table", { name: "Resumes not ranked yet" });
    await waitFor(() => expect(within(left).getAllByRole("row").slice(1)).toHaveLength(1));
    expect(screen.getByRole("button", { name: "Rank resumes" })).toBeDisabled();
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
    await pick(user);
    const table = await screen.findByRole("table", { name: "Resumes not ranked yet" });
    await user.click(within(table).getByRole("checkbox", { name: "Choose Kiran Rao to rank" }));
    await user.click(screen.getByRole("button", { name: "Rank 1 resume" }));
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
    expect(asha).toHaveTextContent("Missing Kafka · 2 of 3");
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
    await user.click(await screen.findByRole("checkbox", { name: "Choose Asha Rao" }));
    // The ranked list's pager.
    await user.click(screen.getAllByRole("button", { name: "Next" }).at(-1) as HTMLElement);
    await user.click(await screen.findByRole("checkbox", { name: "Choose Meera Iyer" }));
    const bar = screen.getByRole("region", { name: "2 chosen" });
    await user.click(within(bar).getByRole("button", { name: "Schedule interviews" }));
    const dialog = await screen.findByRole("dialog", { name: "Schedule 2 interviews" });
    await user.click(within(dialog).getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() =>
      expect(assignApi.assignInterviews).toHaveBeenCalledWith(
        expect.objectContaining({ application_ids: ["a-1", "a-3"] }),
      ),
    );
    await user.click(await within(dialog).findByRole("button", { name: "Done" }));
    expect(screen.queryByRole("region", { name: /chosen/ })).not.toBeInTheDocument();
  });

  it("tells the dialog the job is a draft, so scheduling opens it first", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" jobStatus="draft" canOpenJob canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Choose Asha Rao" }));
    const bar = screen.getByRole("region", { name: "1 chosen" });
    await user.click(within(bar).getByRole("button", { name: "Schedule interviews" }));
    const dialog = await screen.findByRole("dialog", { name: "Schedule an interview" });
    expect(
      within(dialog).getByRole("button", { name: "Open job, schedule and invite" }),
    ).toBeInTheDocument();
  });

  it("selects a whole page, and clears it", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Choose everyone on this page" }));
    const bar = screen.getByRole("region", { name: "2 chosen" });
    await user.click(within(bar).getByRole("button", { name: "Clear" }));
    expect(screen.getByRole("checkbox", { name: "Choose Asha Rao" })).not.toBeChecked();
  });

  it("lists who is being scheduled, and leaves out whoever is removed there", async () => {
    const user = userEvent.setup();
    vi.mocked(assignApi.assignInterviews).mockResolvedValue({ created: [], skipped: [] });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Choose everyone on this page" }));
    await user.click(screen.getByRole("button", { name: "Schedule interviews" }));
    const dialog = await screen.findByRole("dialog", { name: "Schedule 2 interviews" });
    const people = within(dialog).getByRole("list", { name: "Who is being scheduled" });
    expect(people).toHaveTextContent("Asha RaoRavi Kumar");
    await user.click(within(people).getByRole("button", { name: "Remove Asha Rao" }));
    expect(screen.getByRole("dialog", { name: "Schedule an interview" })).toBe(dialog);
    await user.click(within(dialog).getByRole("button", { name: "Schedule and invite" }));
    await waitFor(() =>
      expect(assignApi.assignInterviews).toHaveBeenCalledWith(
        expect.objectContaining({ application_ids: ["a-2"] }),
      ),
    );
  });

  it("rejects several at once with one reason, leaving out who has an interview", async () => {
    const user = userEvent.setup();
    const MEERA = ranked({
      application_id: "a-3",
      candidate: { ...ranked({}).candidate, id: "c-3", name: "Meera Iyer" },
      interview_status: "cancelled",
    });
    vi.mocked(api.listScreeningResults).mockResolvedValue({
      items: [ranked({}), RAVI, MEERA],
      next_cursor: null,
    });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule={false} />);
    await user.click(await screen.findByRole("checkbox", { name: "Choose everyone on this page" }));
    const bar = screen.getByRole("region", { name: "3 chosen" });
    expect(within(bar).queryByRole("button", { name: "Schedule interviews" })).toBeNull();
    await user.click(within(bar).getByRole("button", { name: "Reject…" }));
    const dialog = await screen.findByRole("dialog", { name: "Reject 2 candidates?" });
    expect(within(dialog).getByRole("note")).toHaveTextContent("1 candidate is left out");
    expect(within(dialog).getByRole("note")).toHaveTextContent("Asha Rao");
    await user.click(within(dialog).getByRole("button", { name: "Reject 2 candidates" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Enter a reason.");
    expect(within(dialog).getByLabelText("Reason")).toHaveFocus();
    expect(api.actOnApplications).not.toHaveBeenCalled();
    await user.type(within(dialog).getByLabelText("Reason"), "No backend work");
    await user.click(within(dialog).getByRole("button", { name: "Reject 2 candidates" }));
    await waitFor(() =>
      expect(api.actOnApplications).toHaveBeenCalledWith("j-1", {
        application_ids: ["a-2", "a-3"],
        action: "reject",
        reason: "No backend work",
      }),
    );
    await waitFor(() => expect(screen.queryByRole("region", { name: /chosen/ })).toBeNull());
  });

  it("shortlists at once, and asks why only when it goes against the ranking", async () => {
    const user = userEvent.setup();
    vi.mocked(api.actOnApplications).mockRejectedValueOnce(
      new ApiProblem({
        type: "about:blank",
        title: "Say why",
        status: 422,
        code: "reason-required",
      }),
    );
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Choose Ravi Kumar" }));
    await user.click(screen.getByRole("button", { name: "Shortlist" }));
    const dialog = await screen.findByRole("dialog", { name: "Shortlist 1 candidate?" });
    await user.type(within(dialog).getByLabelText("Reason"), "Strong projects");
    await user.click(within(dialog).getByRole("button", { name: "Shortlist 1 candidate" }));
    await waitFor(() =>
      expect(api.actOnApplications).toHaveBeenLastCalledWith("j-1", {
        application_ids: ["a-2"],
        action: "shortlist",
        reason: "Strong projects",
      }),
    );
  });

  it("offers neither ranking nor scheduling to a reader who may do neither", async () => {
    renderAdmin(<RankingTab jobId="j-1" canRank={false} canSchedule={false} />);
    await screen.findByRole("table", { name: "Ranked candidates for this job" });
    expect(screen.queryByRole("table", { name: "Resumes not ranked yet" })).not.toBeInTheDocument();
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
    expect(screen.queryByRole("table", { name: "Resumes not ranked yet" })).not.toBeInTheDocument();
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
      document_id: "d-1",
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
        scoring_version: 1,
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

  it("shows a quote once when it backs several skills", async () => {
    const user = userEvent.setup();
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const line = "Languages: Python, TypeScript, JavaScript, SQL, Java";
    vi.mocked(api.getApplicationScreening).mockResolvedValue({
      application_id: "a-1",
      job_id: "j-1",
      stage: "ranked",
      rank: 1,
      document_id: "d-1",
      candidate: ranked({}).candidate,
      result: {
        id: "r-1",
        score: 63,
        factors: {
          required_skills: {
            score: 50,
            evidence: [line, line, "Built REST APIs with Django"],
            supported: true,
          },
        },
        skill_match: {},
        experience: {},
        strengths: ["Strong Python", "Strong Python"],
        concerns: [],
        missing: [],
        knockouts: [],
        semantic_similarity: 0.7,
        blind: true,
        job_version: 1,
        config_version: 1,
        prompt_version: "screening-assess-v1",
        scoring_version: 1,
        model: "mock-llm",
        created_at: "2026-12-10T00:00:00Z",
      },
      history: [],
    });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("button", { name: /Asha Rao.*Explain the ranking/ }));
    const sheet = await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" });
    expect(within(sheet).getAllByText(`From the resume: “${line}”`)).toHaveLength(1);
    expect(within(sheet).getAllByText("Strong Python")).toHaveLength(1);
    expect(errors).not.toHaveBeenCalledWith(
      expect.stringContaining("Encountered two children with the same key"),
      expect.anything(),
      expect.anything(),
    );
    errors.mockRestore();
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
      document_id: "d-1",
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
