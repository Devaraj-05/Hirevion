import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as defaultsApi from "@/interviews/api";
import * as assignApi from "@/interviews/assigned-api";
import { answerMessages } from "@/messages/test-data";
import * as roundsApi from "@/rounds/api";
import { Shortcuts } from "@/shortcuts/shortcuts";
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
vi.mock("@/messages/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/messages/api")>()),
  listTemplates: vi.fn(),
  previewMessage: vi.fn(),
  getCandidateEmails: vi.fn(),
}));
vi.mock("@/rounds/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/rounds/api")>()),
  getJobRounds: vi.fn(),
  moveToRound: vi.fn(),
  getApplicationRounds: vi.fn(),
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
    similarity_status: "ready",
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

/** Opens the resumes left to rank, folded away once some are ranked. */
async function unrankedList(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Choose which to rank" }));
  return screen.findByRole("table", { name: "Resumes not ranked yet" });
}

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

const NO_ROUNDS: roundsApi.JobRounds = { rounds: [], archived: [], unplaced: 0, suggested: [] };
const inRounds = (...names: string[]): roundsApi.JobRounds => ({
  ...NO_ROUNDS,
  rounds: names.map((name, index) => ({
    id: `r-${index + 1}`,
    position: index + 1,
    name,
    kind: "other",
    owner_id: null,
    owner_name: null,
    instructions: "",
    interview_template_id: null,
    interview_template_name: null,
    waiting: 1,
    decided: 0,
    archived: false,
  })),
});

beforeEach(() => {
  resetNavigation("/jobs/j-1", "tab=ranking");
  answerMessages();
  vi.mocked(roundsApi.getJobRounds).mockResolvedValue(NO_ROUNDS);
  vi.mocked(roundsApi.getApplicationRounds).mockResolvedValue({
    current: null,
    rounds: [],
    moves: [],
    notes: [],
    can_note: false,
  });
  vi.mocked(api.getScreeningSummary).mockResolvedValue(summary());
  vi.mocked(api.listScreeningResults).mockResolvedValue({
    items: [ranked({}), RAVI],
    next_cursor: null,
  });
  vi.mocked(api.listUnranked).mockResolvedValue({ items: UNRANKED, next_cursor: null });
  vi.mocked(api.rankResumes).mockReset();
  vi.mocked(api.rankNext).mockReset();
  vi.mocked(api.actOnApplications).mockReset().mockResolvedValue({ applications: [], email: null });
  vi.mocked(defaultsApi.getInterviewDefaults).mockResolvedValue({
    duration_minutes: 45,
  } as defaultsApi.InterviewDefaults);
});

describe("RankingTab", () => {
  it("shows where the ranking stands", async () => {
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const glance = await screen.findByLabelText("Ranking at a glance");
    expect(glance).toHaveTextContent(
      "Resumes30Ranked2Eligible0Needs review0Not eligible0Shortlisted0",
    );
    expect(screen.getByText("2 resumes are still being read.")).toBeInTheDocument();
  });

  it("shows the buckets and match categories at a glance", async () => {
    vi.mocked(api.getScreeningSummary).mockResolvedValue(
      summary({
        screened: 20,
        buckets: { eligible: 12, review: 5, not_eligible: 3 },
        categories: { strong: 3, good: 6, partial: 8, limited: 2, review: 1 },
        stages: { ranked: 18, shortlisted: 2, parsed: 6 },
        suggested: 9,
      }),
    );
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const glance = await screen.findByLabelText("Ranking at a glance");
    expect(glance).toHaveTextContent(
      "Resumes30Ranked20Eligible12Needs review5Not eligible3Shortlisted2",
    );
    const categories = screen.getByRole("list", { name: "Match categories" });
    expect(categories).toHaveTextContent("Strong3Good6Partial8Limited2Review1");
    const buckets = screen.getByRole("group", { name: "Show candidates" });
    expect(within(buckets).getByRole("button", { name: "All 20" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(buckets).getByRole("button", { name: "Not eligible 3" })).toBeInTheDocument();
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
      "4.2 yrs relevant",
      "of 6 yrs",
      "Shows Python, SQL",
      "Missing Kafka",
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
      candidate: ranked({}).candidate,
      result: null,
      history: [],
    });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    expect(
      await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" }),
    ).toBeInTheDocument();
  });

  it("ranks only the resumes chosen, and nothing by itself", async () => {
    const user = userEvent.setup();
    vi.mocked(api.rankResumes).mockResolvedValue(2);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const table = await unrankedList(user);
    expect(within(table).getAllByRole("row").slice(1)).toHaveLength(3);
    expect(api.rankResumes).not.toHaveBeenCalled();
    expect(api.rankNext).not.toHaveBeenCalled();
    await user.click(within(table).getByRole("checkbox", { name: "Choose Meera Iyer to rank" }));
    await user.click(within(table).getByRole("checkbox", { name: "Choose Zoya Khan to rank" }));
    await user.click(screen.getByRole("button", { name: "Rank 2 resumes" }));
    await waitFor(() => expect(api.rankResumes).toHaveBeenCalledWith("j-1", ["a-3", "a-5"]));
  });

  it("chooses a whole page of unranked resumes at once", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const table = await unrankedList(user);
    await user.click(
      within(table).getByRole("checkbox", { name: "Choose every resume on this page" }),
    );
    expect(screen.getByRole("button", { name: "Rank 3 resumes" })).toBeEnabled();
  });

  it("follows a run until every resume asked for is ranked", async () => {
    const user = userEvent.setup();
    vi.mocked(api.rankResumes).mockResolvedValue(10);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule pollMs={20} />);
    const table = await unrankedList(user);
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
    expect(vi.mocked(api.listUnranked).mock.calls.length).toBeGreaterThan(listed);
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    const left = await unrankedList(user);
    await waitFor(() => expect(within(left).getAllByRole("row").slice(1)).toHaveLength(1));
  });

  it("ranks the next so many, or all of them, without ticking each", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getScreeningSummary).mockResolvedValue(summary({ unranked: 312 }));
    vi.mocked(api.rankNext).mockResolvedValue(100);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const many = await screen.findByLabelText("How many to rank");
    expect(
      within(many)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Next 25", "Next 50", "Next 100", "Next 250", "All 312"]);
    await user.selectOptions(many, "100");
    await user.click(screen.getByRole("button", { name: "Rank the next 100" }));
    await waitFor(() => expect(api.rankNext).toHaveBeenCalledWith("j-1", 100));
    expect(await screen.findByText("Ranking 0 of 100…")).toBeInTheDocument();
  });

  it("lists the resumes to rank by itself while none is ranked", async () => {
    vi.mocked(api.getScreeningSummary).mockResolvedValue(summary({ screened: 0 }));
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    expect(
      await screen.findByRole("table", { name: "Resumes not ranked yet" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Choose which to rank" })).toBeNull();
  });

  it("offers only all of them when few are left", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getScreeningSummary).mockResolvedValue(summary({ unranked: 3 }));
    vi.mocked(api.rankNext).mockResolvedValue(3);
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("button", { name: "Rank all 3" }));
    expect(screen.queryByLabelText("How many to rank")).toBeNull();
    await waitFor(() => expect(api.rankNext).toHaveBeenCalledWith("j-1", 3));
  });

  it("finds a ranked candidate by name or email, keeping it in the URL", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const search = await screen.findByRole("searchbox", { name: "Search ranked candidates" });
    await user.type(search, " asha {Enter}");
    await waitFor(() =>
      expect(api.listScreeningResults).toHaveBeenLastCalledWith(
        "j-1",
        expect.objectContaining({ q: "asha" }),
      ),
    );
    expect(router.replace).toHaveBeenLastCalledWith("/jobs/j-1?tab=ranking&q=asha", {
      scroll: false,
    });
    // The counts are of the whole ranking, so they aren't shown for a search.
    expect(screen.getByRole("button", { name: "All" })).toBeInTheDocument();
  });

  it("says when a search finds nobody", async () => {
    resetNavigation("/jobs/j-1", "tab=ranking&q=zz");
    vi.mocked(api.listScreeningResults).mockResolvedValue({ items: [], next_cursor: null });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    expect(await screen.findByText("No ranked candidate matches “zz”")).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search ranked candidates" })).toHaveValue("zz");
  });

  it("shortlists everyone chosen at once", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Select all on this page" }));
    const bar = screen.getByRole("region", { name: "2 selected" });
    await user.click(within(bar).getByRole("button", { name: "Shortlist…" }));
    const dialog = await screen.findByRole("dialog", { name: "Shortlist 2 candidates?" });
    expect(api.actOnApplications).not.toHaveBeenCalled();
    await user.click(await within(dialog).findByRole("button", { name: "Shortlist 2 and email" }));
    await waitFor(() =>
      expect(api.actOnApplications).toHaveBeenCalledWith("j-1", {
        application_ids: ["a-1", "a-2"],
        action: "shortlist",
        email: {
          subject: "About {{job}}: shortlisted",
          body: "Hello {{first_name}}, shortlisted.",
          template_id: null,
          send_at: null,
        },
      }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: /selected/ })).not.toBeInTheDocument(),
    );
  });

  it("asks why when shortlisting goes against the ranking", async () => {
    const user = userEvent.setup();
    vi.mocked(api.actOnApplications).mockRejectedValueOnce(
      new ApiProblem({
        type: "about:blank",
        status: 422,
        code: "reason-required",
        title: "A decision against the ranking needs a reason",
      }),
    );
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Select Ravi Kumar" }));
    await user.click(screen.getByRole("button", { name: "Shortlist…" }));
    const dialog = await screen.findByRole("dialog", { name: "Shortlist Ravi Kumar?" });
    const without = within(dialog).getByRole("button", { name: "Shortlist without email" });
    await user.click(without);
    expect(await within(dialog).findByText(/goes against the ranking/)).toBeVisible();
    await user.type(within(dialog).getByLabelText("Why shortlisted?"), "Strong referral");
    await user.click(without);
    await waitFor(() =>
      expect(api.actOnApplications).toHaveBeenLastCalledWith("j-1", {
        application_ids: ["a-2"],
        action: "shortlist",
        reason: "Strong referral",
      }),
    );
  });

  it("moves, ticks and decides with the keyboard, asking before it decides", async () => {
    const user = userEvent.setup();
    renderAdmin(
      <main id="main">
        <RankingTab jobId="j-1" canRank canSchedule />
        <Shortcuts help={false} onHelp={() => {}} />
      </main>,
    );
    await screen.findByRole("button", { name: /Asha Rao.*Explain the ranking/ });
    await user.keyboard("jj");
    expect(screen.getByRole("button", { name: /Ravi Kumar.*Explain the ranking/ })).toHaveFocus();
    // With nobody ticked it is about the row in focus.
    await user.keyboard("s");
    expect(await screen.findByRole("dialog", { name: "Shortlist Ravi Kumar?" })).toBeVisible();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.actOnApplications).not.toHaveBeenCalled();
    // With some ticked it is about them.
    await user.keyboard("xkx");
    expect(screen.getByRole("checkbox", { name: "Select Asha Rao" })).toBeChecked();
    await user.keyboard("r");
    expect(await screen.findByRole("dialog", { name: "Reject 2 candidates?" })).toBeVisible();
  });

  it("walks through the candidates of the page from the open sheet", async () => {
    const user = userEvent.setup();
    resetNavigation("/jobs/j-1", "tab=ranking&candidate=a-1");
    vi.mocked(api.getApplicationScreening).mockImplementation(async (id) => ({
      application_id: id,
      job_id: "j-1",
      stage: "ranked",
      rank: id === "a-1" ? 1 : 2,
      candidate: id === "a-1" ? ranked({}).candidate : RAVI.candidate,
      result: null,
      history: [],
    }));
    renderAdmin(
      <main id="main">
        <RankingTab jobId="j-1" canRank canSchedule />
        <Shortcuts help={false} onHelp={() => {}} />
      </main>,
    );
    const first = await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" });
    expect(await within(first).findByText("1 of 2 on this page")).toBeInTheDocument();
    expect(within(first).getByRole("button", { name: "Previous" })).toBeDisabled();
    await user.keyboard("j");
    const second = await screen.findByRole("dialog", { name: "Why Ravi Kumar ranks #2" });
    expect(within(second).getByRole("button", { name: "Next" })).toBeDisabled();
    expect(router.replace).toHaveBeenLastCalledWith("/jobs/j-1?tab=ranking&candidate=a-2", {
      scroll: false,
    });
    await user.click(within(second).getByRole("button", { name: "Previous" }));
    expect(await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" })).toBeVisible();
  });

  it("compares two to four of them side by side", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Select Ravi Kumar" }));
    expect(screen.queryByRole("link", { name: "Compare" })).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: "Select Asha Rao" }));
    expect(screen.getByRole("link", { name: "Compare" })).toHaveAttribute(
      "href",
      "/jobs/j-1/compare?c=a-2&c=a-1",
    );
  });

  it("rejects everyone chosen only after naming them and asking why", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Select all on this page" }));
    await user.click(screen.getByRole("button", { name: "Reject…" }));
    const dialog = await screen.findByRole("dialog", { name: "Reject 2 candidates?" });
    expect(dialog).toHaveTextContent("Asha Rao");
    expect(dialog).toHaveTextContent("Ravi Kumar");
    const confirm = within(dialog).getByRole("button", { name: "Reject without email" });
    await user.click(confirm);
    expect(within(dialog).getByText("Write the reason first.")).toBeVisible();
    expect(api.actOnApplications).not.toHaveBeenCalled();
    await user.type(within(dialog).getByLabelText("Why rejected?"), "Not enough backend work");
    await user.click(confirm);
    await waitFor(() =>
      expect(api.actOnApplications).toHaveBeenCalledWith("j-1", {
        application_ids: ["a-1", "a-2"],
        action: "reject",
        reason: "Not enough backend work",
      }),
    );
  });

  it("shows each one's round, keeps to one round, and moves those chosen after a preview", async () => {
    const user = userEvent.setup();
    vi.mocked(roundsApi.getJobRounds).mockResolvedValue(inRounds("Round 1", "HR"));
    vi.mocked(api.listScreeningResults).mockResolvedValue({
      items: [ranked({ round_id: "r-1" }), RAVI],
      next_cursor: null,
    });
    vi.mocked(roundsApi.moveToRound).mockResolvedValue({
      moved: [{ application_id: "a-1", name: "Asha Rao", from_round_id: "r-1" }],
      skipped: [],
    });
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    const table = await screen.findByRole("table", { name: "Ranked candidates for this job" });
    expect(await within(table).findByRole("columnheader", { name: "Round" })).toBeInTheDocument();
    expect(within(table).getByText("In no round")).toBeInTheDocument();

    await user.selectOptions(screen.getByRole("combobox", { name: "Round" }), "Round 1");
    await waitFor(() =>
      expect(api.listScreeningResults).toHaveBeenLastCalledWith(
        "j-1",
        expect.objectContaining({ round: "r-1" }),
      ),
    );
    expect(router.replace).toHaveBeenLastCalledWith(
      "/jobs/j-1?tab=ranking&round=r-1",
      expect.anything(),
    );

    await user.click(await screen.findByRole("checkbox", { name: "Select Asha Rao" }));
    await user.click(screen.getByRole("button", { name: "Move to round…" }));
    const dialog = screen.getByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText("Round"), "HR");
    await within(dialog).findByText("1 candidate moves to HR:");
    await user.type(within(dialog).getByLabelText("Why"), "Good talk");
    await user.click(within(dialog).getByRole("button", { name: "Move 1 candidate" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(roundsApi.moveToRound).toHaveBeenLastCalledWith("j-1", {
      application_ids: ["a-1"],
      round_id: "r-2",
      reason: "Good talk",
    });
    expect(screen.queryByRole("button", { name: "Move to round…" })).not.toBeInTheDocument();
  });

  it("offers no rounds for a job that has none", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule />);
    await user.click(await screen.findByRole("checkbox", { name: "Select Asha Rao" }));
    expect(screen.queryByRole("combobox", { name: "Round" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Round" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Move to round…" })).not.toBeInTheDocument();
  });

  it("offers only the decisions to a reader who may not schedule", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank canSchedule={false} />);
    await user.click(await screen.findByRole("checkbox", { name: "Select Asha Rao" }));
    const bar = screen.getByRole("region", { name: "1 selected" });
    expect(within(bar).queryByRole("button", { name: "Schedule interviews" })).toBeNull();
    expect(within(bar).getByRole("button", { name: "Shortlist…" })).toBeEnabled();
    expect(within(bar).getByRole("button", { name: "Email…" })).toBeEnabled();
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
    const table = await unrankedList(user);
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
    // The ranked list's pager is the last one; the resumes still to rank have their own above.
    await user.click(screen.getAllByRole("button", { name: "Next" }).at(-1) as HTMLElement);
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

  it("offers a reader who may neither rank nor schedule only the comparison", async () => {
    const user = userEvent.setup();
    renderAdmin(<RankingTab jobId="j-1" canRank={false} canSchedule={false} />);
    await screen.findByRole("table", { name: "Ranked candidates for this job" });
    expect(screen.queryByRole("table", { name: "Resumes not ranked yet" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Select all on this page" }));
    const bar = screen.getByRole("region", { name: /2/ });
    expect(within(bar).getByRole("link", { name: "Compare" })).toBeVisible();
    // Nothing that decides, writes, moves or schedules: only to clear the choice.
    expect(within(bar).getAllByRole("button")).toEqual([
      within(bar).getByRole("button", { name: "Clear" }),
    ]);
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
        similarity_status: "ready",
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
        similarity_status: "ready",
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
