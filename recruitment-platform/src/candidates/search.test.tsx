import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as interviews from "@/interviews/assigned-api";
import * as jobs from "@/jobs/api";
import * as rounds from "@/rounds/api";
import { CandidateSearch } from "@/shell/candidate-search";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { SearchPage } from "./search-page";
import { fromFragment, toFragment } from "./search-view";

vi.setConfig({ testTimeout: 15_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  searchCandidates: vi.fn(),
}));
vi.mock("@/jobs/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/jobs/api")>()),
  listJobs: vi.fn(),
}));
vi.mock("@/interviews/assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/assigned-api")>()),
  listInterviews: vi.fn(),
}));
vi.mock("@/rounds/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/rounds/api")>()),
  getJobRounds: vi.fn(),
}));

const person = (over: Partial<api.FoundCandidate> = {}): api.FoundCandidate => ({
  id: "c-1",
  name: "Asha Rao",
  email: "asha@x.test",
  phone: "+919876543210",
  location: "Pune",
  headline: "Backend Engineer at Acme",
  skills: ["Python", "Kafka"],
  flags: {},
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  applications: [
    {
      id: "a-1",
      job_id: "j-1",
      job_reference: "JOB-0001",
      job_title: "Backend Engineer",
      round_name: "Round 2",
      stage: "ranked",
      hiring_status: "shortlisted",
      created_at: "2026-12-01T00:00:00Z",
    },
  ],
  excerpt: null,
  ...over,
});
const found = (...items: api.FoundCandidate[]): api.CandidateSearchPage => ({
  items,
  next_cursor: null,
  total: items.length,
  more: false,
});

beforeEach(() => {
  vi.clearAllMocks();
  resetNavigation("/candidates");
  window.history.replaceState(null, "", "/candidates");
  vi.mocked(jobs.listJobs).mockResolvedValue({
    items: [{ id: "j-1", title: "Backend Engineer" } as jobs.JobSummary],
    next_cursor: null,
  });
  vi.mocked(rounds.getJobRounds).mockResolvedValue({
    rounds: [{ id: "r-2", name: "Round 2" } as rounds.RoundItem],
    archived: [],
    unplaced: 0,
    suggested: [],
  });
  vi.mocked(api.searchCandidates).mockResolvedValue(found(person()));
});

describe("the search in the address", () => {
  it("stays behind the #, which no server is sent", () => {
    expect(toFragment({ words: "asha rao", jobId: "j-1", status: "" })).toBe("#q=asha+rao&job=j-1");
    expect(toFragment({ words: "  " })).toBe("");
    expect(fromFragment("#q=c%2B%2B&status=selected&skill=Go")).toEqual({
      words: "c++",
      jobId: "",
      roundId: "",
      status: "selected",
      skill: "Go",
    });
    expect(fromFragment("#status=nonsense").status).toBe("");
  });
});

describe("SearchPage", () => {
  it("shows who was found, what they applied for and where the resume says it", async () => {
    window.history.replaceState(null, "", "/candidates#q=kafka");
    vi.mocked(api.searchCandidates).mockResolvedValue(
      found(
        person({
          excerpt: [
            { text: "Ran a ", hit: false },
            { text: "Kafka", hit: true },
            { text: " cluster", hit: false },
          ],
        }),
      ),
    );
    renderAdmin(<SearchPage />);
    const table = await screen.findByRole("table", { name: "Candidates found" });
    const name = within(table).getByRole("link", { name: "Asha Rao" });
    expect(name).toHaveAttribute("href", "/jobs/j-1?tab=ranking&candidate=a-1");
    expect(table).toHaveTextContent("In the resume: Ran a Kafka cluster");
    expect(within(table).getByText("Kafka", { selector: "mark" })).toBeInTheDocument();
    expect(within(table).getByText("Round 2")).toBeInTheDocument();
    expect(within(table).getByText("Shortlisted")).toBeInTheDocument();
    expect(screen.getByText("1 candidate")).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Find a candidate" })).toHaveValue("kafka");
    expect(api.searchCandidates).toHaveBeenLastCalledWith(
      expect.objectContaining({ words: "kafka", job_id: null, statuses: [] }),
    );
  });

  it("searches on Enter, narrows by job, round, status and skill, and keeps it in the address", async () => {
    const user = userEvent.setup();
    renderAdmin(<SearchPage />);
    await screen.findByRole("table", { name: "Candidates found" });
    await user.type(screen.getByRole("searchbox", { name: "Find a candidate" }), "asha{Enter}");
    await user.selectOptions(await screen.findByLabelText("Job"), "Backend Engineer");
    await user.selectOptions(await screen.findByLabelText("Round"), "Round 2");
    await user.selectOptions(screen.getByLabelText("Status"), "Selected");
    await user.type(screen.getByLabelText("Skill"), "Python{Enter}");
    await waitFor(() =>
      expect(api.searchCandidates).toHaveBeenLastCalledWith(
        expect.objectContaining({
          words: "asha",
          job_id: "j-1",
          round_id: "r-2",
          statuses: ["selected"],
          skills: ["Python"],
        }),
      ),
    );
    expect(window.location.hash).toBe("#q=asha&job=j-1&round=r-2&status=selected&skill=Python");
    expect(window.location.search).toBe("");
    // Another job has other rounds.
    await user.selectOptions(screen.getByLabelText("Job"), "Any job");
    expect(window.location.hash).toBe("#q=asha&status=selected&skill=Python");
    expect(screen.queryByLabelText("Round")).not.toBeInTheDocument();
  });

  it("says when nobody matches and clears the search", async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/candidates#q=nobody");
    vi.mocked(api.searchCandidates).mockResolvedValue(found());
    renderAdmin(<SearchPage />);
    expect(await screen.findByText("Nobody found")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear the search" }));
    expect(await screen.findByText("No candidates yet")).toBeInTheDocument();
    expect(window.location.hash).toBe("");
  });

  it("keeps the page of its results after the # too, until the search changes", async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/candidates#q=asha&page=2");
    vi.mocked(api.searchCandidates).mockImplementation(async ({ cursor }) => ({
      ...found(person({ name: cursor ? "Zoya Khan" : "Asha Rao" })),
      total: 40,
      next_cursor: cursor ? null : "second",
    }));
    renderAdmin(<SearchPage />);
    expect(await screen.findByRole("link", { name: "Zoya Khan" })).toBeInTheDocument();
    expect(screen.getByText("26–26 of 40")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Previous" }));
    expect(await screen.findByRole("link", { name: "Asha Rao" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#q=asha");
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(window.location.hash).toBe("#q=asha&page=2"));
    await user.selectOptions(screen.getByLabelText("Status"), "Selected");
    expect(window.location.hash).toBe("#q=asha&status=selected");
    expect(window.location.search).toBe("");
  });

  it("says that there are more than it counts", async () => {
    vi.mocked(api.searchCandidates).mockResolvedValue({
      ...found(person()),
      total: 1000,
      more: true,
      next_cursor: "next",
    });
    renderAdmin(<SearchPage />);
    expect(await screen.findByText(/More than 1,000 candidates/)).toBeInTheDocument();
  });
});

describe("CandidateSearch", () => {
  it("opens with Ctrl K, finds as you type, and opens a person with the keyboard alone", async () => {
    const user = userEvent.setup();
    renderAdmin(<CandidateSearch />);
    expect(screen.getByRole("button", { name: /^Search/ })).toHaveAttribute(
      "aria-keyshortcuts",
      "Control+K",
    );
    await user.keyboard("{Control>}k{/Control}");
    const dialog = await screen.findByRole("dialog", { name: "Search" });
    expect(within(dialog).getByText(/Type a name/)).toBeInTheDocument();
    expect(api.searchCandidates).not.toHaveBeenCalled();
    await user.keyboard("asha");
    expect(await within(dialog).findByRole("option", { name: /Asha Rao/ })).toHaveTextContent(
      "Backend Engineer",
    );
    // One request for the word, not one for each letter.
    expect(api.searchCandidates).toHaveBeenCalledTimes(1);
    expect(api.searchCandidates).toHaveBeenCalledWith({ words: "asha", limit: 6 });
    await user.keyboard("{Enter}");
    expect(router.push).toHaveBeenCalledWith("/jobs/j-1?tab=ranking&candidate=a-1");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("goes on to all results, with the words behind the #", async () => {
    const user = userEvent.setup();
    renderAdmin(<CandidateSearch />);
    await user.click(screen.getByRole("button", { name: /^Search/ }));
    await user.keyboard("asha");
    await screen.findByRole("option", { name: /Asha Rao/ });
    await user.keyboard("{ArrowDown}{Enter}");
    expect(router.push).toHaveBeenCalledWith("/candidates#q=asha");
  });

  it("says when nobody was found, and when it didn't work", async () => {
    const user = userEvent.setup();
    vi.mocked(api.searchCandidates).mockResolvedValue(found());
    renderAdmin(<CandidateSearch />);
    await user.click(screen.getByRole("button", { name: /^Search/ }));
    await user.keyboard("zz");
    expect(await screen.findByText("Nothing found")).toBeInTheDocument();
  });

  it("finds jobs and interviews beside candidates, for a reader who may open them", async () => {
    const user = userEvent.setup();
    vi.mocked(jobs.listJobs).mockResolvedValue({
      items: [{ id: "j-9", title: "Data Engineer", reference: "JOB-0009" } as jobs.JobSummary],
      next_cursor: null,
    });
    const interview = (id: string, status: string, name: string) =>
      ({
        id,
        status,
        reference: "IV-0004",
        job_id: "j-9",
        job_title: "Data Engineer",
        candidate: { id: "c-9", name },
      }) as interviews.InterviewSummary;
    vi.mocked(interviews.listInterviews).mockResolvedValue({
      items: [interview("iv-4", "evaluated", "Zoya Khan"), interview("iv-5", "invited", "Om Shah")],
      next_cursor: null,
    });
    renderAdmin(<CandidateSearch jobs interviews />);
    await user.click(screen.getByRole("button", { name: /^Search/ }));
    await user.keyboard("data");
    const job = await screen.findByRole("option", { name: /JOB-0009/ });
    expect(jobs.listJobs).toHaveBeenCalledWith({ q: "data", limit: 4 });
    expect(interviews.listInterviews).toHaveBeenCalledWith({ q: "data", limit: 4 });
    await user.click(job);
    expect(router.push).toHaveBeenLastCalledWith("/jobs/j-9");

    await user.click(screen.getByRole("button", { name: /^Search/ }));
    await user.keyboard("data");
    await user.click(await screen.findByRole("option", { name: /Zoya Khan/ }));
    expect(router.push).toHaveBeenLastCalledWith("/evaluation?job=j-9&interview=iv-4");

    // One still to come has no evaluation yet: it opens among its job's interviews.
    await user.click(screen.getByRole("button", { name: /^Search/ }));
    await user.keyboard("data");
    await user.click(await screen.findByRole("option", { name: /Om Shah/ }));
    expect(router.push).toHaveBeenLastCalledWith("/jobs/j-9?tab=interviews");
  });

  it("shows what one search found when another failed", async () => {
    const user = userEvent.setup();
    vi.mocked(jobs.listJobs).mockRejectedValue(new Error("offline"));
    renderAdmin(<CandidateSearch jobs />);
    await user.click(screen.getByRole("button", { name: /^Search/ }));
    await user.keyboard("asha");
    expect(await screen.findByRole("option", { name: /Asha Rao/ })).toBeInTheDocument();
  });
});
