import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { ComparisonPage } from "./comparison-page";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (original) => ({
  ...(await original<typeof api>()),
  getComparison: vi.fn(),
  exportComparison: vi.fn(),
}));

const ASHA = "00000000-0000-4000-8000-000000000001";
const RAVI = "00000000-0000-4000-8000-000000000002";
const ZOYA = "00000000-0000-4000-8000-000000000003";

const scored = (value: number): api.ComparedScore => ({ state: "scored", value, changed: false });
const without = (state: api.ComparedScore["state"]): api.ComparedScore => ({
  state,
  value: null,
  changed: false,
});

const INTERVIEW: NonNullable<api.Compared["interview"]> = {
  interview_id: "i-1",
  reference: "INT-1",
  status: "completed",
  completed_at: "2026-12-10T10:00:00Z",
  overall: scored(7.4),
  withheld_reason: null,
  coverage: 0.9,
  communication: scored(8),
  skills: [{ name: "Kafka", required: true, score: scored(6), questions: 2, not_answered: 0 }],
  coding: { state: "scored", points: 82, questions: 1, worth_a_look: 0 },
  strengths: [{ text: "Explains trade-offs", at_ms: 65_000 }],
  concerns: [],
  quotes: [{ text: "We split it by tenant", at_ms: 130_000, about: "Kafka" }],
  integrity: { watched: true, noted: 2, confirmed: 0, set_aside: 0, to_review: 2 },
  recorded: true,
};
const RESUME: NonNullable<api.Compared["resume"]> = {
  score: 81,
  category: null,
  coverage: 1,
  eligibility: "pass",
  relevant_months: 60,
  must_haves: [
    { key: "degree", label: "Degree", status: "pass", quote: "B.Tech, 2016", confirmed: false },
  ],
  skills: [{ name: "Python", required: true, status: "match", months: 60, quote: "5 years" }],
  strengths: ["Led a team"],
  concerns: [],
};

function person(overrides: Partial<api.Compared>): api.Compared {
  return {
    application_id: ASHA,
    candidate_id: "c-1",
    name: "Asha Rao",
    applied_at: "2026-12-01T10:00:00Z",
    stage: "shortlisted",
    decision: "shortlisted",
    round_name: null,
    resume: RESUME,
    interview: INTERVIEW,
    interviews: 1,
    people: [],
    notes: [],
    people_hidden: false,
    ...overrides,
  };
}

const TWO: api.Comparison = {
  job: { id: "j-1", reference: "JOB-7", title: "Backend Engineer" },
  candidates: [
    person({}),
    person({
      application_id: RAVI,
      candidate_id: "c-2",
      name: "Ravi Kumar",
      interview: {
        ...INTERVIEW,
        interview_id: "i-2",
        reference: "INT-2",
        overall: without("withheld"),
        withheld_reason: "low_coverage",
        skills: [
          {
            name: "Kafka",
            required: true,
            score: without("not_measured"),
            questions: 0,
            not_answered: 0,
          },
        ],
        recorded: false,
      },
    }),
  ],
  sees_interviews: true,
  sees_integrity: true,
  can_export: true,
};

const row = (name: RegExp) =>
  screen
    .getAllByRole("row")
    .find((one) =>
      name.test(within(one).queryByRole("rowheader")?.textContent ?? ""),
    ) as HTMLElement;

beforeEach(() => {
  resetNavigation("/jobs/j-1/compare", `c=${ASHA}&c=${RAVI}`);
  vi.mocked(api.getComparison).mockReset().mockResolvedValue(TWO);
  vi.mocked(api.exportComparison)
    .mockReset()
    .mockResolvedValue(new Blob(["a"]));
});

describe("comparing candidates", () => {
  it("puts them side by side in the order of the address, with rows that line up", async () => {
    renderAdmin(<ComparisonPage jobId="j-1" />);
    const table = await screen.findByRole("table");
    expect(api.getComparison).toHaveBeenCalledWith("j-1", [ASHA, RAVI]);
    const heads = within(table)
      .getAllByRole("columnheader")
      .map((head) => head.textContent);
    expect(heads[1]).toContain("Asha Rao");
    expect(heads[2]).toContain("Ravi Kumar");
    const cells = within(row(/^Kafka/)).getAllByRole("cell");
    expect(cells[0]).toHaveTextContent("6");
    expect(cells[1]).toHaveTextContent("Not measured");
    expect(table).not.toHaveTextContent(/winner|best candidate/i);
  });

  it("says a withheld score is withheld, with the reason, and never shows it as a zero", async () => {
    renderAdmin(<ComparisonPage jobId="j-1" />);
    await screen.findByRole("table");
    const cells = within(row(/^Interview score/)).getAllByRole("cell");
    expect(cells[0]).toHaveTextContent("7.4");
    expect(cells[1]).toHaveTextContent("Withheld: not enough to score");
    expect(cells[1]).toHaveTextContent("Too little was covered");
    expect(cells[1]).not.toHaveTextContent("0 of 10");
  });

  it("marks what differs, until that is switched off", async () => {
    renderAdmin(<ComparisonPage jobId="j-1" />);
    await screen.findByRole("table");
    expect(row(/^Interview score/)).toHaveTextContent("Differs");
    expect(row(/^Resume score/)).not.toHaveTextContent("Differs");
    await userEvent.click(screen.getByRole("switch", { name: "Mark what differs" }));
    expect(row(/^Interview score/)).not.toHaveTextContent("Differs");
  });

  it("jumps from a quote to its moment, and only where there is a recording", async () => {
    renderAdmin(<ComparisonPage jobId="j-1" />);
    await screen.findByRole("table");
    const cells = within(row(/^In their words/)).getAllByRole("cell");
    const jump = within(cells[0] as HTMLElement).getByRole("link", { name: /2:10/ });
    expect(jump.getAttribute("href")).toContain("i-1");
    expect(jump.getAttribute("href")).toContain("130000");
    expect(cells[1]).toHaveTextContent("We split it by tenant");
    expect(within(cells[1] as HTMLElement).queryByRole("link")).toBeNull();
  });

  it("keeps the recruiter's order and hidden names in the address, to share", async () => {
    renderAdmin(<ComparisonPage jobId="j-1" />);
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Move Ravi Kumar left" }));
    expect(router.replace).toHaveBeenLastCalledWith(`/jobs/j-1/compare?c=${RAVI}&c=${ASHA}`, {
      scroll: false,
    });
    await userEvent.click(screen.getByRole("switch", { name: "Hide names" }));
    expect(router.replace).toHaveBeenLastCalledWith(
      `/jobs/j-1/compare?c=${ASHA}&c=${RAVI}&names=hidden`,
      { scroll: false },
    );
    // Two are the fewest there can be.
    expect(screen.queryByRole("button", { name: /out of the comparison/ })).toBeNull();
  });

  it("shows numbers for names when they are hidden, also in the file", async () => {
    resetNavigation("/jobs/j-1/compare", `c=${ASHA}&c=${RAVI}&names=hidden`);
    renderAdmin(<ComparisonPage jobId="j-1" />);
    const table = await screen.findByRole("table");
    expect(table).toHaveTextContent("Candidate 1");
    expect(table).not.toHaveTextContent("Asha Rao");
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Download CSV" }));
    await waitFor(() =>
      expect(api.exportComparison).toHaveBeenCalledWith("j-1", [ASHA, RAVI], false),
    );
  });

  it("offers no file to someone who may not export", async () => {
    vi.mocked(api.getComparison).mockResolvedValue({ ...TWO, can_export: false });
    renderAdmin(<ComparisonPage jobId="j-1" />);
    await screen.findByRole("table");
    expect(screen.queryByRole("button", { name: "Download CSV" })).toBeNull();
  });

  it("asks for at least two, and says when the link leads nowhere for this reader", async () => {
    resetNavigation("/jobs/j-1/compare", `c=${ZOYA}`);
    const { unmount } = renderAdmin(<ComparisonPage jobId="j-1" />);
    expect(screen.getByText("Choose two to four candidates")).toBeInTheDocument();
    expect(api.getComparison).not.toHaveBeenCalled();
    unmount();
    resetNavigation("/jobs/j-1/compare", `c=${ASHA}&c=${RAVI}`);
    vi.mocked(api.getComparison).mockRejectedValue(
      new ApiProblem({ type: "", title: "Not found", status: 404, code: "not-found" }),
    );
    renderAdmin(<ComparisonPage jobId="j-1" />);
    expect(await screen.findByText("These candidates can't be compared")).toBeInTheDocument();
  });
});
